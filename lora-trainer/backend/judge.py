import asyncio
import re
from weakref import WeakValueDictionary

from src.plugin_api import generate_ulid

from . import captions, dataset_items, dataset_versions, identity, paths, runs, sample_notes

VERDICTS_FILE = "verdicts.json"
REFERENCES = 3
SIDE = 1024
YES, NO = "yes", "no"
ANSWER = re.compile(rf"\b({YES}|{NO})\b", re.IGNORECASE)
QUESTION = (
    "The last image was drawn by an image model. {references} one pose, gesture or action: {class_word}. "
    "Compare only the position of the body, the arms, the legs and the hands, and the action. "
    "Ignore who the person is, their clothes, the setting, the framing and the style of the image. "
    "Does the last image show the same pose or action? Reply with one word, yes or no."
)
ONE_BEFORE = "The image before it shows"
SEVERAL_BEFORE = "The images before it show"
LOCKS = WeakValueDictionary()


def verdict(reply):
    found = {word.lower() for word in ANSWER.findall(reply)}
    return None if len(found) != 1 else float(found == {YES})


def _spread(files):
    if len(files) <= REFERENCES:
        return files
    return [files[index * (len(files) - 1) // (REFERENCES - 1)] for index in range(REFERENCES)]


def _shown(path, folder):
    copy = folder / generate_ulid()
    captions.reduce(path, copy, SIDE)
    return copy


def _media(files, storage):
    return [{"value": path.relative_to(storage).as_posix(), "media_type": dataset_items.IMAGE} for path in files]


async def _ask(user, question, references, sample, folder, storage):
    from src.plugin_api import prompts

    copy = await asyncio.to_thread(_shown, sample, folder)
    try:
        reply = await prompts.write_prompt_for_preset(user.id, question, media=_media([*references, copy], storage))
    except prompts.PromptWriteRefused as refused:
        if refused.code not in captions.ONE_FILE_CODES:
            raise
        return None
    finally:
        copy.unlink(missing_ok=True)
    return verdict(reply["text"])


async def _judge(user, run, missing, verdicts):
    storage = paths.storage_dir().resolve()
    folder = paths.roots().tmp.resolve()
    folder.mkdir(parents=True, exist_ok=True)
    class_word = dataset_versions.manifest(run["dataset_version_id"])["class_word"]
    references = []
    try:
        for path in _spread(dataset_versions.images(run["dataset_version_id"])):
            references.append(await asyncio.to_thread(_shown, path, folder))
        question = QUESTION.format(references=SEVERAL_BEFORE if len(references) > 1 else ONE_BEFORE, class_word=class_word)
        for path in missing:
            verdicts[path] = await _ask(user, question, references, paths.run_folder(run["id"]) / path, folder, storage)
            sample_notes.write(run["id"], VERDICTS_FILE, verdicts)
    finally:
        for path in references:
            path.unlink(missing_ok=True)


def _store(listed, verdicts):
    for row_id, samples in listed.items():
        if all(sample["path"] in verdicts for sample in samples):
            scored = [{**sample, identity.SCORE: verdicts[sample["path"]]} for sample in samples]
            runs.score_checkpoint(row_id, scored, identity.mean(sample[identity.SCORE] for sample in scored))


async def score(user, run):
    from src.plugin_api import prompts

    async with LOCKS.setdefault(run["id"], asyncio.Lock()):
        listed = {row["id"]: identity.samples(run, row) for row in runs.checkpoints_of(run["id"]) if row["samples"] is None}
        verdicts = sample_notes.read(run["id"], VERDICTS_FILE)
        missing = [sample["path"] for samples in listed.values() for sample in samples if sample["path"] not in verdicts]
        problem = ""
        if missing:
            writer = captions.writer_state(user)
            problem = "" if writer["available"] else writer["message"]
        if missing and not problem:
            try:
                await _judge(user, run, missing, verdicts)
            except prompts.PromptWriteRefused as refused:
                problem = str(refused)
        _store(listed, verdicts)
        return problem
