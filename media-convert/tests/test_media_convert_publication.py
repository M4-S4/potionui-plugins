import dataclasses
import inspect
import shutil
import threading
import time
from pathlib import Path

import pytest
from PIL import Image

from src.features.generation.file_repository import FileRepository
from src.features.media.media_types import MediaTypeResolver
from src.features.media.records import Upload
from src.features.media.upload_repository import UploadRepository
from src.features.media_tools.jobs import MediaToolJobManager
from src.features.media_tools.repository import MediaToolParamsRepository
from src.features.media_tools.service import MediaToolService
from src.features.plugins.records import Plugin
from src.features.plugins.repository import PluginRepository
from src.platform.filesystem.storage_driver import LocalFileStorageDriver
from src.platform.http.errors import InvalidInputError
from src.platform.media_tools.ffmpeg import FfmpegRunner
from src.platform.media_tools import MediaToolRegistry
from src.platform.media_tools.ops import register_core_tools
from src.platform.plugins import runtime_registries
from src.platform.plugins.registry import PluginRegistry
from src.plugin_api import limits
from src.plugin_api.testing import scratch_database, use_database

from .conftest import PLUGIN_ROOT, make_audio, make_image, make_video, need_encoders, run_ffmpeg

USER = "mc-user"
WAIT_SECONDS = 60
MB = 1 << 20


class Guard:
    def __init__(self):
        self.admits = []

    def check(self, request):
        return None

    def admit(self, request):
        self.admits.append(request)
        return []


@pytest.fixture
def library(tmp_path, monkeypatch):
    database = scratch_database(tmp_path / "db.sqlite")
    with use_database(database):
        with database.get_cursor() as cursor:
            cursor.execute(
                "INSERT INTO users (id, username, email, password_hash, account_type) VALUES (?, ?, ?, ?, ?)",
                (USER, USER, "mc-user", "hash", "USER"),
            )
        marketplace, local = tmp_path / "marketplace", tmp_path / "local"
        marketplace.mkdir()
        shutil.copytree(PLUGIN_ROOT, local / "media-convert", ignore=shutil.ignore_patterns("tests", "__pycache__"))
        tools = MediaToolRegistry()
        register_core_tools(tools)
        plugins = PluginRegistry(str(marketplace), str(local), media_tool_registry=tools)
        monkeypatch.setattr(runtime_registries, "_global_plugin_registry", plugins)
        assert plugins.enable_plugin("media-convert")
        storage = tmp_path / "storage"
        (storage / "uploads").mkdir(parents=True)
        guard = Guard()
        jobs = MediaToolJobManager()
        service = MediaToolService(
            registry=tools,
            params_repository=MediaToolParamsRepository(),
            upload_repository=UploadRepository(),
            file_repository=FileRepository(),
            media_type_resolver=MediaTypeResolver(),
            storage_driver=LocalFileStorageDriver(str(storage)),
            limit_guard=guard,
            jobs=jobs,
            scratch_root=tmp_path / "scratch",
            thumbnail_runner=lambda work: work(),
        )
        yield Library(service, guard, storage / "uploads", tools, jobs)
        jobs.join_all()


class Library:
    def __init__(self, service, guard, uploads, tools, jobs):
        self.service, self.guard, self.uploads, self.tools, self.jobs = service, guard, uploads, tools, jobs
        self.repo = UploadRepository()

    def add(self, path, name, kind):
        stored = self.uploads / f"src-{len(list(self.uploads.iterdir()))}{Path(path).suffix}"
        shutil.copyfile(path, stored)
        return self.repo.create(Upload(
            user_id=USER, filename=stored.name, original_filename=name, media_type=kind,
            mime_type=MediaTypeResolver().get_media_type(stored.suffix), file_size=stored.stat().st_size,
        ))

    def run(self, tool, params, *items):
        return self.service.run_blocking(
            USER, [{"tool": tool, "params": params}], [{"item_id": item.id} for item in items], timeout=WAIT_SECONDS,
        )

    def file(self, item):
        return self.uploads / item.filename

    def rows(self):
        return self.repo.list_for_user(USER, limit=100)

    def thumbnails(self, item):
        row = self.repo.get_by_id(item.id, USER)
        found = [getattr(row, f"thumbnail_{size}") for size in ("small", "medium", "large")]
        return [path for path in found if path and (self.uploads / path).is_file()]


def test_the_six_tools_register_from_the_manifest_for_the_library_and_the_history(library):
    ours = {
        "media-convert.image", "media-convert.video", "media-convert.audio", "media-convert.extract-audio",
        "media-convert.animation", "media-convert.lighten",
    }
    for scope in ("library", "history"):
        listed = {tool.id: tool for tool in library.service.catalog(USER, scope=scope) if tool.source == "media-convert"}
        assert set(listed) == ours
        assert all(tool.runnable for tool in listed.values())
    assert not [tool for tool in library.service.catalog(USER, scope="field") if tool.source == "media-convert"]
    for_videos = {tool.id for tool in library.service.catalog(USER, kind="video", scope="library") if tool.source == "media-convert"}
    assert for_videos == {"media-convert.video", "media-convert.extract-audio", "media-convert.animation", "media-convert.lighten"}


def test_a_png_published_as_webp_keeps_its_name_with_the_new_extension(library, source_dir):
    item = library.add(make_image(source_dir / "a.png", size=(120, 80), mode="RGBA", color=(10, 200, 10, 128)), "Chat.png", "image")

    result = library.run("media-convert.image", {"format": "webp"}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Chat.webp"
    assert made.media_type == "image" and made.mime_type == "image/webp"
    assert made.filename.endswith(".webp") and made.id != item.id
    assert library.thumbnails(made)
    assert made.thumbnail_small or made.thumbnail_medium or made.thumbnail_large
    with Image.open(library.file(made)) as image:
        assert image.format == "WEBP" and image.size == (120, 80)
    assert library.guard.admits[-1].incoming_bytes == library.file(made).stat().st_size
    assert library.repo.get_by_id(item.id, USER).original_filename == "Chat.png"


def test_a_selection_of_three_converts_in_one_run_and_one_admission(library, source_dir):
    items = [
        library.add(make_image(source_dir / f"{index}.jpg", size=(40 + index, 30)), f"Photo {index}.jpg", "image")
        for index in range(3)
    ]

    result = library.run("media-convert.image", {"format": "png"}, *items)

    assert result.ok, result.error
    assert sorted(made.original_filename for made in result.items) == ["Photo 0.png", "Photo 1.png", "Photo 2.png"]
    assert len(library.guard.admits) == 1
    assert library.guard.admits[0].item_bytes == tuple(library.file(made).stat().st_size for made in result.items)
    assert len(library.rows()) == 6


def test_a_video_is_published_as_mp4_with_its_thumbnails(library, source_dir):
    need_encoders("libx264", "aac")
    item = library.add(make_video(source_dir / "a.mkv", size=(64, 48)), "Holiday.mkv", "video")

    result = library.run("media-convert.video", {"format": "mp4", "quality": "small"}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Holiday.mp4" and made.mime_type == "video/mp4"
    row = library.repo.get_by_id(made.id, USER)
    assert row.media_type == "video" and row.width == 64 and row.height == 48
    assert library.thumbnails(made)


def test_sound_extracted_from_a_video_is_a_new_sound_item(library, source_dir):
    need_encoders("libx264", "aac", "libmp3lame")
    item = library.add(make_video(source_dir / "a.mp4"), "Holiday.mp4", "video")

    result = library.run("media-convert.extract-audio", {"format": "mp3"}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Holiday.mp3"
    assert made.media_type == "audio" and made.mime_type == "audio/mpeg"


def test_a_sound_is_published_in_its_new_format(library, source_dir):
    need_encoders("libopus")
    item = library.add(make_audio(source_dir / "a.wav", codec_args=("-c:a", "pcm_s16le")), "Voice.wav", "audio")

    result = library.run("media-convert.audio", {"format": "ogg"}, item)

    assert result.ok, result.error
    assert result.items[0].original_filename == "Voice.ogg"
    assert result.items[0].mime_type == "audio/ogg"


def test_a_video_without_sound_is_refused_by_the_core_before_the_tool_runs(library, source_dir):
    item = library.add(make_video(source_dir / "a.mp4", audio=False), "Silent.mp4", "video")

    result = library.run("media-convert.extract-audio", {}, item)

    assert result.status == "failed"
    assert (result.error.code, result.error.message) == ("unsupported_media", "Extract sound needs a video with sound")
    assert len(library.rows()) == 1 and library.guard.admits == []


def test_a_refusal_shows_the_plugin_message_and_publishes_nothing(library, source_dir):
    frames = [Image.new("RGB", (16, 16), color) for color in ("red", "blue")]
    path = source_dir / "loop.gif"
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=100, loop=0)
    item = library.add(path, "Loop.gif", "image")

    result = library.run("media-convert.image", {"format": "png"}, item)

    assert result.status == "failed"
    assert result.error.code == "tool_failed"
    assert result.error.message == "This image is animated (2 frames); Media Converter converts still images only"
    assert len(library.rows()) == 1 and library.guard.admits == []


def test_the_admin_thread_setting_reaches_ffmpeg(library, source_dir, monkeypatch):
    need_encoders("libx264", "aac")
    repository = PluginRepository()
    repository.create_plugin(Plugin(
        id="media-convert", name="Media Converter", version="0.1.0", type="backend-only", enabled=True,
        manifest_path=str(PLUGIN_ROOT / "manifest.yml"),
    ))
    repository.set_plugin_setting("media-convert", "ffmpeg_threads", "2")
    seen = []
    runner = type(library.tools.get("media-convert.video").impl)
    real = runner.run

    def spy(self, inputs, params, ctx):
        outputs = real(self, inputs, params, ctx)
        seen.extend(ctx.commands)
        return outputs

    monkeypatch.setattr(runner, "run", spy)
    item = library.add(make_video(source_dir / "a.mp4"), "Clip.mp4", "video")

    assert library.run("media-convert.video", {"format": "mov"}, item).ok

    assert seen and seen[-1][seen[-1].index("-threads") + 1] == "2"


def test_cancelling_a_run_kills_the_encode_and_publishes_nothing(library, source_dir):
    need_encoders("libx264", "aac")
    path = make_video(source_dir / "long.mp4", seconds=20.0, size=(640, 360), fps=25, source="testsrc2")
    item = library.add(path, "Long.mp4", "video")

    run_id = library.service.start_run(USER, [{"tool": "media-convert.video", "params": {"quality": "high"}}], [{"item_id": item.id}])
    deadline = time.monotonic() + WAIT_SECONDS
    while library.service.get_run(USER, run_id).progress <= 0.0 and time.monotonic() < deadline:
        threading.Event().wait(0.05)
    library.service.cancel_run(USER, run_id)
    run = library.jobs.wait(USER, run_id, WAIT_SECONDS)

    assert run.status == "cancelled"
    assert run.items == []
    assert len(library.rows()) == 1 and library.guard.admits == []


def test_an_svg_drawing_is_refused_by_the_core_before_the_tool_runs(library, source_dir):
    path = source_dir / "icon.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>', encoding="utf-8")
    item = library.add(path, "Icon.svg", "image")

    result = library.run("media-convert.image", {"format": "png"}, item)

    assert (result.status, result.error.code, result.error.message) == ("failed", "unsupported_media", "This image cannot be read")


def test_a_vector_item_is_refused_by_the_core_before_the_tool_runs(library, source_dir):
    path = source_dir / "drawing.svg"
    path.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"/>', encoding="utf-8")
    item = library.add(path, "Drawing.svg", "vector")

    with pytest.raises(InvalidInputError) as refused:
        library.run("media-convert.image", {"format": "png"}, item)

    assert (refused.value.code, refused.value.message) == ("unsupported_media", "A vector file cannot be edited with media tools")
    assert len(library.rows()) == 1


def test_one_refused_item_fails_the_whole_selection(library, source_dir):
    frames = [Image.new("RGB", (16, 16), color) for color in ("red", "blue")]
    loop = source_dir / "loop.gif"
    frames[0].save(loop, save_all=True, append_images=frames[1:], duration=100, loop=0)
    items = [library.add(make_image(source_dir / "a.jpg"), "Photo.jpg", "image"), library.add(loop, "Loop.gif", "image")]

    result = library.run("media-convert.image", {"format": "png"}, *items)

    assert result.status == "failed" and result.items == []
    assert len(library.rows()) == 2


def test_an_image_above_the_pixel_cap_shows_the_plugin_message(library, source_dir):
    path = source_dir / "huge.png"
    Image.new("1", (8193, 8192), 0).save(path)
    item = library.add(path, "Huge.png", "image")

    result = library.run("media-convert.image", {"format": "jpeg"}, item)

    assert result.status == "failed"
    assert result.error.message.startswith("This image is 8193 × 8192 pixels; Media Converter takes images of up to 67 million")


def replace(library, tool, params, item):
    return library.service.run_blocking(
        USER, [{"tool": tool, "params": params}], [{"item_id": item.id}], {"mode": "replace"}, timeout=WAIT_SECONDS,
    )


def test_the_window_offers_replace_on_the_four_tools_that_keep_the_kind(library):
    listed = {tool.id: tool.produces for tool in library.service.catalog(USER, scope="library") if tool.source == "media-convert"}
    assert {tool_id for tool_id, produces in listed.items() if produces == "same"} == {
        "media-convert.image", "media-convert.video", "media-convert.audio", "media-convert.lighten",
    }


def test_a_replace_puts_the_new_content_in_the_same_item_with_the_new_extension(library, source_dir):
    item = library.add(make_image(source_dir / "a.png", size=(32, 24)), "Chat.png", "image")

    result = replace(library, "media-convert.image", {"format": "webp"}, item)

    assert result.ok and result.replaced
    row = library.repo.get_by_id(item.id, USER)
    assert row.original_filename == "Chat.webp"
    assert row.filename.endswith(".webp") and row.mime_type == "image/webp"
    assert len(library.rows()) == 1


def test_a_sound_replaced_by_its_mp3_takes_the_mp3_name(library, source_dir):
    need_encoders("libmp3lame")
    item = library.add(make_audio(source_dir / "a.wav"), "Voice.wav", "audio")

    result = replace(library, "media-convert.audio", {"format": "mp3"}, item)

    assert result.ok and result.replaced
    row = library.repo.get_by_id(item.id, USER)
    assert row.original_filename == "Voice.mp3" and row.mime_type == "audio/mpeg"
    assert len(library.rows()) == 1


def test_a_lightened_video_can_replace_its_original(library, source_dir):
    need_encoders("libx264", "aac")
    item = library.add(make_video(source_dir / "a.mkv", seconds=2.0, size=(64, 48)), "Holiday.mkv", "video")

    result = replace(library, "media-convert.lighten", {"target": 8}, item)

    assert result.ok and result.replaced, result.error
    row = library.repo.get_by_id(item.id, USER)
    assert row.original_filename == "Holiday.mp4" and row.mime_type == "video/mp4"
    assert len(library.rows()) == 1


@pytest.mark.parametrize("tool", ["media-convert.extract-audio", "media-convert.animation"])
def test_a_tool_that_changes_the_kind_cannot_replace(library, source_dir, tool):
    item = library.add(make_video(source_dir / "a.mp4", seconds=1.0), "Clip.mp4", "video")

    with pytest.raises(InvalidInputError) as refused:
        replace(library, tool, {}, item)

    assert refused.value.code == "replace_not_allowed"
    assert len(library.rows()) == 1


def test_a_video_becomes_a_looping_gif_item_with_a_thumbnail(library, source_dir):
    need_encoders("libx264", "aac", "gif")
    item = library.add(make_video(source_dir / "a.mp4", seconds=2.0, size=(64, 48)), "Holiday.mp4", "video")

    result = library.run("media-convert.animation", {"length": 1}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Holiday.gif"
    assert made.media_type == "image" and made.mime_type == "image/gif"
    assert library.thumbnails(made)
    with Image.open(library.file(made)) as image:
        assert image.format == "GIF" and image.n_frames > 1 and image.info.get("loop") == 0


def test_a_video_becomes_an_animated_webp_item(library, source_dir):
    need_encoders("libx264", "aac", "libwebp_anim")
    item = library.add(make_video(source_dir / "a.mp4", seconds=2.0, size=(64, 48)), "Holiday.mp4", "video")

    result = library.run("media-convert.animation", {"format": "webp", "length": 1}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Holiday.webp" and made.mime_type == "image/webp"
    with Image.open(library.file(made)) as image:
        assert image.format == "WEBP" and image.n_frames > 1


def test_a_lightened_video_is_a_new_mp4_item_under_its_target(library, source_dir):
    need_encoders("libx264", "aac")
    item = library.add(make_video(source_dir / "a.mkv", seconds=2.0, size=(64, 48)), "Holiday.mkv", "video")

    result = library.run("media-convert.lighten", {"target": 8}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Holiday.mp4" and made.mime_type == "video/mp4"
    assert library.file(made).stat().st_size < 8 * 1000 * 1000
    assert library.thumbnails(made)


def core_records_sound():
    return "has_audio" in {field.name for field in dataclasses.fields(Upload)}


def test_the_library_records_whether_each_result_has_sound(library, source_dir):
    need_encoders("libx264", "aac", "libmp3lame")
    if not core_records_sound():
        pytest.skip("this core does not record the sound of a Library item")
    item = library.add(make_video(source_dir / "a.mkv", seconds=2.0, size=(64, 48)), "Holiday.mkv", "video")

    silent = library.run("media-convert.lighten", {"target": 8, "keep_sound": False}, item)
    voiced = library.run("media-convert.lighten", {"target": 8}, item)
    sound = library.run("media-convert.extract-audio", {"format": "mp3"}, item)

    for result in (silent, voiced, sound):
        assert result.ok, result.error
    stored = [library.repo.get_by_id(result.items[0].id, USER).has_audio for result in (silent, voiced, sound)]
    assert stored == [False, True, True]
    assert [result.items[0].has_audio for result in (silent, voiced, sound)] == stored


def test_h265_switched_off_is_refused_when_the_run_is_planned(library, source_dir, monkeypatch):
    item = library.add(make_video(source_dir / "a.mp4"), "Clip.mp4", "video")
    started = []
    monkeypatch.setattr(FfmpegRunner, "run", lambda self, *args, **kwargs: started.append(args))

    with pytest.raises(InvalidInputError) as refused:
        library.run("media-convert.video", {"format": "hevc"}, item)

    assert refused.value.code == "invalid_params" and refused.value.extra.get("field") == "format"
    assert refused.value.message.startswith("MP4 (H.265) is turned off on this server")
    steps = [{"tool": "media-convert.video", "params": {"format": "mp4"}}, {"tool": "media-convert.video", "params": {"format": "hevc"}}]
    with pytest.raises(InvalidInputError) as chained:
        library.service.run_blocking(USER, steps, [{"item_id": item.id}], timeout=WAIT_SECONDS)
    assert chained.value.extra.get("step_index") == 1
    assert started == []
    assert len(library.rows()) == 1 and library.guard.admits == []


def test_the_admin_switch_lets_h265_through_the_real_settings(library, source_dir):
    need_encoders("libx265", "aac")
    repository = PluginRepository()
    repository.create_plugin(Plugin(
        id="media-convert", name="Media Converter", version="0.3.0", type="backend-only", enabled=True,
        manifest_path=str(PLUGIN_ROOT / "manifest.yml"),
    ))
    repository.set_plugin_setting("media-convert", "allow_h265", "true")
    item = library.add(make_video(source_dir / "a.mp4", seconds=0.5), "Clip.mp4", "video")

    result = library.run("media-convert.video", {"format": "hevc"}, item)

    assert result.ok, result.error
    [made] = result.items
    assert made.original_filename == "Clip.mp4" and made.mime_type == "video/mp4"


def plugin_constants(library):
    impl = library.tools.get("media-convert.audio").impl
    return vars(inspect.getmodule(type(impl)))["make_room"].__globals__


@pytest.fixture
def scratch_peak(tmp_path, monkeypatch):
    seen = []
    real = FfmpegRunner.run
    scratch = tmp_path / "scratch"

    def run_folder(args):
        folders = set()
        for arg in args:
            try:
                folders.add(Path(str(arg)).relative_to(scratch).parts[0])
            except (ValueError, IndexError):
                continue
        [folder] = folders
        return scratch / folder

    def measured(self, args, *rest, **kwargs):
        folder = run_folder(args)
        try:
            return real(self, args, *rest, **kwargs)
        finally:
            files = [path for path in folder.rglob("*") if path.is_file()]
            seen.append((sum(path.stat().st_size for path in files), sorted(path.name for path in files)))

    monkeypatch.setattr(FfmpegRunner, "run", measured)
    return seen


def chain(library, items, *formats):
    steps = [{"tool": "media-convert.audio", "params": {"format": fmt}} for fmt in formats]
    return library.service.run_blocking(USER, steps, [{"item_id": item.id} for item in items], timeout=3 * WAIT_SECONDS)


def quiet_surround(source_dir, index):
    path = source_dir / f"quiet{index}.flac"
    run_ffmpeg("-f", "lavfi", "-i", "anullsrc=r=48000:cl=5.1", "-t", "59", "-sample_fmt", "s16", "-c:a", "flac", path)
    return path


def test_two_sounds_through_five_steps_stay_within_the_run_budget(library, source_dir, monkeypatch, scratch_peak):
    need_encoders("flac")
    items = [library.add(quiet_surround(source_dir, index), f"Quiet{index}.flac", "audio") for index in range(2)]
    constants = plugin_constants(library)
    monkeypatch.setitem(constants, "RUN_BUDGET", 300 * MB)

    result = chain(library, items, "wav", "flac", "wav", "flac", "wav")

    assert result.ok, result.error
    assert 150 * MB < max(size for size, _ in scratch_peak) <= 300 * MB
    scratch_peak.clear()
    monkeypatch.setitem(constants, "RUN_BUDGET", 100 * MB)

    result = chain(library, items, "wav", "flac", "wav", "flac", "wav")

    assert result.status == "failed"
    assert result.error.message == (
        "This run would write more than 100 MB, the most Media Converter writes in one run; convert fewer items at a time"
    )
    assert max(size for size, _ in scratch_peak) <= 100 * MB
    assert len(library.rows()) == 4


def talks(library, source_dir, count):
    return [
        library.add(make_audio(source_dir / f"{index}.mp3", seconds=10, channels=2, codec_args=("-c:a", "libmp3lame")), f"Talk {index}.mp3", "audio")
        for index in range(count)
    ]


def test_an_ordinary_selection_converts_and_a_larger_one_stops_at_the_run_budget(library, source_dir, monkeypatch, scratch_peak):
    need_encoders("libmp3lame")
    items = talks(library, source_dir, 6)

    result = library.run("media-convert.audio", {"format": "wav"}, *items)

    assert result.ok, result.error
    assert len(result.items) == 6
    scratch_peak.clear()
    monkeypatch.setitem(plugin_constants(library), "RUN_BUDGET", 5 * MB)

    result = library.run("media-convert.audio", {"format": "wav"}, *items)

    assert result.status == "failed" and "convert fewer items at a time" in result.error.message
    assert len(scratch_peak) == 2
    assert max(size for size, _ in scratch_peak) <= 5 * MB
    assert len(library.rows()) == 12


def test_the_storage_left_to_the_user_is_read_by_the_real_service(library, source_dir, monkeypatch, scratch_peak):
    need_encoders("libmp3lame")
    items = talks(library, source_dir, 3)
    asked = []

    def status(user_id, kind):
        asked.append((user_id, kind))
        if kind == "storage_bytes":
            return limits.LimitStatus(kind=kind, limit=4 * MB, used=0)
        return limits.LimitStatus(kind=kind)

    monkeypatch.setattr(limits, "limit_status", status)

    result = library.run("media-convert.audio", {"format": "wav"}, *items)

    assert result.status == "failed"
    assert result.error.message.startswith("This result would not fit in what is left of your storage")
    assert (USER, "storage_bytes") in asked
    assert len(scratch_peak) == 2 and library.guard.admits == []


def test_a_core_step_before_the_tool_counts_toward_the_run_budget(library, source_dir, monkeypatch, scratch_peak):
    need_encoders("flac")
    path = source_dir / "noise.flac"
    run_ffmpeg("-f", "lavfi", "-i", "anoisesrc=d=20:c=white:r=44100", "-ac", "2", "-sample_fmt", "s16", "-c:a", "flac", path)
    item = library.add(path, "Noise.flac", "audio")
    monkeypatch.setitem(plugin_constants(library), "RUN_BUDGET", 4 * MB + MB // 2)

    alone = library.run("media-convert.audio", {"format": "wav"}, item)
    assert alone.ok, alone.error
    scratch_peak.clear()

    steps = [{"tool": "volume", "params": {"unit": "percent", "percent": 50}}, {"tool": "media-convert.audio", "params": {"format": "wav"}}]
    result = library.service.run_blocking(USER, steps, [{"item_id": item.id}], timeout=WAIT_SECONDS)

    assert result.status == "failed" and "convert fewer items at a time" in result.error.message
    [(size, [name])] = scratch_peak
    assert name.endswith(".flac") and size > MB
