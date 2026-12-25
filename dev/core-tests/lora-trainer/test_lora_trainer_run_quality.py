import importlib
import json

import torch
from safetensors.torch import load_file

from test_lora_trainer_moss_io import caption_encoder, vae_file  # noqa: F401
from test_lora_trainer_support import engine  # noqa: F401
from test_lora_trainer_tiny_run import cache_files, dataset_dir, denoiser_128, edit_config, events, lora_weights, make_run, of_type, run  # noqa: F401

STEPS = 4
LR = 1.0e-2


def trained(make_run, name, **changes):
    run_dir = make_run(name, training__max_steps=STEPS, optimizer__lr=LR, **changes)
    assert run(run_dir) == 0
    return run_dir, lora_weights(run_dir, STEPS)


def same(first, second):
    return first.keys() == second.keys() and all(torch.equal(first[name], second[name]) for name in first)


def delta_norm(weights):
    total = 0.0
    for key, up in weights.items():
        if key.endswith(".lora_up.weight"):
            down = weights[key.replace(".lora_up.", ".lora_down.")]
            total += ((up @ down) ** 2).sum().item()
    return total**0.5


def progress(run_dir):
    return of_type(events(run_dir), "progress")


def test_an_anchor_weight_of_zero_trains_the_same_weights_as_a_run_file_without_it(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    zero_dir, zero = trained(make_run, "zero", lora__anchor_weight=0.0)
    assert same(plain, zero)
    assert all("lora_norm" not in event for event in progress(zero_dir))


def test_the_anchor_keeps_the_lora_delta_smaller_and_each_step_reports_its_norm(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    anchored_dir, anchored = trained(make_run, "anchored", lora__anchor_weight=1.0e3)
    assert delta_norm(anchored) < delta_norm(plain)
    norms = [event["lora_norm"] for event in progress(anchored_dir)]
    assert len(norms) == STEPS
    assert all(norm > 0 for norm in norms)


def test_the_anchor_adds_its_gradient_once_per_step_whatever_the_accumulation(make_run, monkeypatch):
    training = importlib.import_module("engine.training")
    monkeypatch.setattr(training.Trainer, "micro_step", lambda self, batch: sum(parameter.sum() for parameter in self.injection.parameters()))
    _single_dir, single = trained(make_run, "single", lora__anchor_weight=10.0, training__grad_accumulation=1)
    _triple_dir, triple = trained(make_run, "triple", lora__anchor_weight=10.0, training__grad_accumulation=3)
    _free_dir, free = trained(make_run, "free", training__grad_accumulation=1)
    assert same(single, triple)
    assert not same(single, free)


def test_a_rank_floor_equal_to_the_rank_trains_the_same_weights_as_a_run_file_without_it(make_run):
    _plain_dir, plain = trained(make_run, "plain", lora__rank=4)
    _full_dir, full = trained(make_run, "full", lora__rank=4, lora__rank_by_sigma=4)
    assert same(plain, full)


def test_at_full_noise_a_rank_floor_of_one_trains_only_the_first_rank_of_every_lora(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    monkeypatch.setattr(type(adapter), "sample_sigmas", lambda self, count, generator, noise: torch.ones(count))
    _floor_dir, floor = trained(make_run, "floor", lora__rank=4, lora__rank_by_sigma=1)
    ups = [tensor for key, tensor in floor.items() if key.endswith(".lora_up.weight")]
    assert ups
    assert all(torch.count_nonzero(up[:, 1:]) == 0 for up in ups)
    assert any(torch.count_nonzero(up[:, :1]) for up in ups)


def test_the_rank_floor_is_cleared_before_the_samples_are_drawn(make_run, monkeypatch):
    lora = importlib.import_module("engine.lora")
    drawing = importlib.import_module("engine.drawing")
    denoise = drawing.denoise
    masks = []

    def recording(adapter, module, *args):
        masks.append([wrapper.mask for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)])
        return denoise(adapter, module, *args)

    monkeypatch.setattr(drawing, "denoise", recording)
    run_dir = make_run("sampled", training__max_steps=2, samples__every_steps=1, samples__at_start=False, lora__rank=4, lora__rank_by_sigma=1)
    assert run(run_dir) == 0
    assert masks
    assert all(found and all(mask is None for mask in found) for found in masks)


FACE = [0.0, 0.0, 0.5, 0.5]


def with_faces(run_dir, face=FACE):
    captions = dataset_dir(run_dir) / "captions.json"
    document = json.loads(captions.read_text(encoding="utf-8"))
    for item in document["items"]:
        item["face"] = face
    captions.write_text(json.dumps(document), encoding="utf-8")
    return run_dir


def masked_run(make_run, name, **changes):
    run_dir = with_faces(make_run(name, training__max_steps=STEPS, optimizer__lr=LR, **changes))
    assert run(run_dir) == 0
    return run_dir, lora_weights(run_dir, STEPS)


def test_a_loss_mask_of_one_trains_the_same_weights_with_or_without_face_boxes(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    _boxed_dir, boxed = masked_run(make_run, "boxed", training__loss_mask=1.0)
    assert same(plain, boxed)


def test_with_a_loss_mask_of_zero_nothing_outside_the_face_box_changes_the_training(make_run, monkeypatch):
    _clean_dir, clean = masked_run(make_run, "clean", training__loss_mask=0.0, dataset__flip=False)
    adapter = importlib.import_module("engine.families").get("moss_image")
    target = type(adapter).target

    def spoiled(self, latents, noise):
        found = target(self, latents, noise).clone()
        rows, columns = found.shape[-2:]
        found[..., (rows + 1) // 2 :, :] += 100.0
        found[..., :, (columns + 1) // 2 :] += 100.0
        return found

    monkeypatch.setattr(type(adapter), "target", spoiled)
    _spoiled_dir, outside = masked_run(make_run, "outside", training__loss_mask=0.0, dataset__flip=False)
    _plain_dir, plain = masked_run(make_run, "plain", training__loss_mask=1.0, dataset__flip=False)
    assert same(clean, outside)
    assert not same(clean, plain)


def test_with_a_face_loss_of_zero_nothing_inside_the_face_box_changes_the_training(make_run, monkeypatch):
    _clean_dir, clean = masked_run(make_run, "clean", training__face_loss=0.0, dataset__flip=False)
    adapter = importlib.import_module("engine.families").get("moss_image")
    target = type(adapter).target

    def spoiled(self, latents, noise):
        found = target(self, latents, noise).clone()
        found[..., :1, :1] += 100.0
        return found

    monkeypatch.setattr(type(adapter), "target", spoiled)
    _spoiled_dir, inside = masked_run(make_run, "inside", training__face_loss=0.0, dataset__flip=False)
    _plain_dir, plain = masked_run(make_run, "plain", training__face_loss=1.0, dataset__flip=False)
    assert same(clean, inside)
    assert not same(clean, plain)


def test_a_loss_mask_on_a_dataset_without_face_boxes_warns_and_trains_like_a_plain_run(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    masked_dir, masked = trained(make_run, "masked", training__loss_mask=0.0)
    assert same(plain, masked)
    assert any("face box" in event["message"] for event in of_type(events(masked_dir), "warning"))


def test_no_extra_area_trains_the_same_weights_as_a_run_file_without_the_key(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    _empty_dir, empty = trained(make_run, "empty", buckets__extra_areas=[])
    assert same(plain, empty)


def test_an_extra_area_caches_the_latents_at_both_sizes_and_trains_on_both(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    forward = type(adapter).forward
    shapes = set()

    def recording(self, module, x, sigma, cond):
        shapes.add(tuple(x.shape[-2:]))
        return forward(self, module, x, sigma, cond)

    monkeypatch.setattr(type(adapter), "forward", recording)
    run_dir = make_run("mixed", training__max_steps=8, buckets__extra_areas=[24 * 24])
    assert run(run_dir) == 0
    sizes = {tuple(load_file(path)["latents"].shape[-2:]) for path in cache_files(run_dir, "latents")}
    assert len(sizes) == 3
    assert shapes == sizes


def test_a_preservation_weight_of_zero_trains_the_same_weights_as_a_run_file_without_it(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    zero_dir, zero = trained(make_run, "zero", training__preservation=0.0)
    assert same(plain, zero)
    assert all("preservation_loss" not in event for event in progress(zero_dir))


def test_preservation_compares_the_lora_with_the_base_on_the_caption_without_the_trigger(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    lora = importlib.import_module("engine.lora")
    forward = type(adapter).forward
    passes = []

    def recording(self, module, x, sigma, cond):
        wrappers = [wrapper for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)]
        passes.append((tuple(cond.mask.sum(1).tolist()), all(wrapper.enabled for wrapper in wrappers), torch.is_grad_enabled()))
        return forward(self, module, x, sigma, cond)

    monkeypatch.setattr(type(adapter), "forward", recording)
    run_dir, kept = trained(make_run, "kept", training__preservation=1.0, dataset__caption_dropout=0.0)
    trained_passes = [entry for entry in passes if entry[2] and entry[1]]
    base_passes = [entry for entry in passes if not entry[1]]
    assert len(base_passes) == len(trained_passes) // 2 == STEPS * 2
    assert all(not grad for _lengths, _enabled, grad in base_passes)
    for main, base, with_lora in zip(trained_passes[0::2], base_passes, trained_passes[1::2]):
        assert base[0] == with_lora[0]
        assert all(short < long for short, long in zip(base[0], main[0]))
    losses = [event["preservation_loss"] for event in progress(run_dir)]
    assert len(losses) == STEPS and losses[0] == 0.0 and losses[-1] > 0.0
    _plain_dir, plain = trained(make_run, "plain", dataset__caption_dropout=0.0)
    assert not same(kept, plain)


def base_passes_of(make_run, monkeypatch, name, **changes):
    adapter = importlib.import_module("engine.families").get("moss_image")
    lora = importlib.import_module("engine.lora")
    forward = type(adapter).forward
    steps = []

    def recording(self, module, x, sigma, cond):
        wrappers = [wrapper for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)]
        if wrappers and not all(wrapper.enabled for wrapper in wrappers):
            steps.append(followed["trainer"].step)
        return forward(self, module, x, sigma, cond)

    followed = {}
    trainer = importlib.import_module("engine.training").Trainer
    preserve = trainer.preserve

    def tracking(self, accumulation):
        followed["trainer"] = self
        return preserve(self, accumulation)

    monkeypatch.setattr(type(adapter), "forward", recording)
    monkeypatch.setattr(trainer, "preserve", tracking)
    run_dir, weights = trained(make_run, name, dataset__caption_dropout=0.0, training__preservation=1.0, **changes)
    return run_dir, weights, steps


def test_preservation_every_one_step_trains_the_same_weights_as_a_run_file_without_the_key(make_run):
    _plain_dir, plain = trained(make_run, "plain", dataset__caption_dropout=0.0, training__preservation=1.0)
    _every_dir, every = trained(make_run, "every", dataset__caption_dropout=0.0, training__preservation=1.0, training__preservation_every=1)
    assert same(plain, every)


def test_preservation_every_two_steps_runs_the_base_pass_only_on_every_other_step(make_run, monkeypatch):
    run_dir, _weights, steps = base_passes_of(make_run, monkeypatch, "every", training__preservation_every=2)
    assert steps and sorted(set(steps)) == list(range(0, STEPS, 2))
    reported = [event["step"] for event in progress(run_dir) if "preservation_loss" in event]
    assert reported == list(range(1, STEPS + 1, 2))


SMALL_AREA = 32 * 32
LARGE_AREA = 64 * 64


def preserved(make_run, monkeypatch, name, **changes):
    adapter = importlib.import_module("engine.families").get("moss_image")
    forward = type(adapter).forward
    passes = []

    def recording(self, module, x, sigma, cond):
        passes.append((x.detach().clone(), sigma.detach().clone()))
        return forward(self, module, x, sigma, cond)

    with monkeypatch.context() as patch:
        patch.setattr(type(adapter), "forward", recording)
        run_dir, weights = trained(make_run, name, **{"buckets__area": LARGE_AREA, "dataset__caption_dropout": 0.0, "training__preservation": 1.0, **changes})
    return run_dir, weights, [passes[start : start + 3] for start in range(0, len(passes), 3)]


def test_a_preservation_area_runs_both_preservation_passes_on_a_smaller_image_with_the_noise_level_of_the_step(make_run, monkeypatch):
    _plain_dir, plain, plain_passes = preserved(make_run, monkeypatch, "plain")
    run_dir, small, passes = preserved(make_run, monkeypatch, "small", training__preservation_area=SMALL_AREA, dataset__flip=False)
    assert len(passes) == len(plain_passes) == STEPS * 2
    sizes = set()
    for main, base, with_lora in passes:
        assert torch.equal(base[0], with_lora[0])
        assert torch.equal(main[1], base[1]) and torch.equal(main[1], with_lora[1])
        assert base[0].shape[0] == main[0].shape[0]
        assert base[0].shape[-2:].numel() < main[0].shape[-2:].numel()
        sizes |= {tuple(main[0].shape[-2:]), tuple(base[0].shape[-2:])}
    assert sizes == {tuple(load_file(path)["latents"].shape[-2:]) for path in cache_files(run_dir, "latents")}
    assert all(torch.equal(main[0], base[0]) for main, base, _with_lora in plain_passes)
    assert not same(plain, small)


def test_a_preservation_area_shows_the_same_image_with_the_same_flip_as_the_training_pass(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    trainer = importlib.import_module("engine.training").Trainer
    attach = trainer.attach
    views = []

    def noting(self, denoiser, conditions, latents):
        views.append(latents)
        return attach(self, denoiser, conditions, latents)

    monkeypatch.setattr(type(adapter), "sample_sigmas", lambda self, count, generator, noise: torch.zeros(count))
    monkeypatch.setattr(trainer, "attach", noting)
    _run_dir, _weights, passes = preserved(make_run, monkeypatch, "small", training__preservation_area=SMALL_AREA)
    latents = views[0]

    def shown(x):
        return [next(view[:2] for view, stored in latents.items() if stored.shape == row.shape and torch.equal(stored.to(row.dtype), row)) for row in x]

    found = [(shown(main[0]), shown(base[0])) for main, base, _with_lora in passes]
    assert all(main == base for main, base in found)
    assert {flip for main, _base in found for _position, flip in main} == {False, True}


def test_a_preservation_area_leaves_the_images_and_the_noise_of_the_training_pass_unchanged(make_run, monkeypatch):
    _plain_dir, _plain, plain_passes = preserved(make_run, monkeypatch, "plain")
    _small_dir, _small, passes = preserved(make_run, monkeypatch, "small", training__preservation_area=SMALL_AREA)
    for (main, _base, _with_lora), (expected, _other_base, _other) in zip(passes, plain_passes, strict=True):
        assert torch.equal(main[0], expected[0]) and torch.equal(main[1], expected[1])


def test_a_preservation_area_larger_than_the_image_never_enlarges_it(make_run, monkeypatch):
    changes = {"buckets__area": SMALL_AREA, "buckets__upscale": True, "training__preservation_area": LARGE_AREA}
    _large_dir, _large, passes = preserved(make_run, monkeypatch, "large", **changes)
    assert all(main[0].shape == base[0].shape for main, base, _with_lora in passes)


def test_a_preservation_area_too_small_for_an_image_ends_the_run_before_training_and_names_the_key(make_run):
    run_dir = make_run("tiny", training__max_steps=STEPS, training__preservation=1.0, training__preservation_area=16)
    assert run(run_dir) == 1
    error = of_type(events(run_dir), "error")[0]
    assert (error["class"], error["detail"]) == ("config", {"key": "training.preservation_area"})
    assert progress(run_dir) == []


def test_a_preservation_area_without_preservation_caches_and_trains_like_a_plain_run(make_run):
    plain_dir, plain = trained(make_run, "plain", buckets__area=LARGE_AREA)
    area_dir, area = trained(make_run, "area", buckets__area=LARGE_AREA, training__preservation_area=SMALL_AREA)
    assert same(plain, area)
    assert len(cache_files(plain_dir, "latents")) == len(cache_files(area_dir, "latents"))


def test_a_run_with_a_preservation_area_resumes_to_the_same_weights(make_run):
    changes = {"training__preservation": 1.0, "buckets__area": LARGE_AREA, "training__preservation_area": SMALL_AREA, "optimizer__lr": LR, "checkpoints__every_steps": 2}
    whole_dir = make_run("whole", training__max_steps=STEPS, **changes)
    assert run(whole_dir) == 0
    halved_dir = make_run("halved", training__max_steps=2, **changes)
    assert run(halved_dir) == 0
    edit_config(halved_dir, training__max_steps=STEPS)
    assert run(halved_dir) == 0
    assert same(lora_weights(whole_dir, STEPS), lora_weights(halved_dir, STEPS))


def test_a_lora_computed_in_the_model_precision_trains_close_to_the_float32_one_in_a_whole_run(make_run):
    _plain_dir, plain = trained(make_run, "plain")
    _default_dir, default = trained(make_run, "default", lora__compute="float32")
    _fast_dir, fast = trained(make_run, "fast", lora__compute="model")
    assert same(plain, default)
    assert not same(plain, fast)
    assert abs(delta_norm(fast) / delta_norm(plain) - 1) < 0.1


def test_the_samples_of_a_checkpoint_are_redrawn_with_the_lora_precision_of_the_run(make_run, monkeypatch):
    lora = importlib.import_module("engine.lora")
    drawing = importlib.import_module("engine.drawing")
    denoise = drawing.denoise
    seen = []

    def recording(adapter, module, *args):
        seen.append({wrapper.compute for wrapper in module.modules() if isinstance(wrapper, lora._LoraWrapper)})
        return denoise(adapter, module, *args)

    monkeypatch.setattr(drawing, "denoise", recording)
    run_dir, _weights = trained(make_run, "fast", lora__compute="model")
    assert importlib.import_module("engine.loop").main(run_dir, f"checkpoints/step-{STEPS:08d}") == 0
    assert seen and all(found == {"model"} for found in seen)


def test_preservation_pulls_the_lora_output_on_class_captions_back_toward_the_base(make_run):
    _plain_dir, plain = trained(make_run, "plain", dataset__caption_dropout=0.0)
    _kept_dir, kept = trained(make_run, "kept", dataset__caption_dropout=0.0, training__preservation=50.0)
    assert delta_norm(kept) < delta_norm(plain)


def test_the_anchor_adds_exactly_its_weight_times_the_gradient_of_the_squared_norm_to_each_step(make_run, monkeypatch):
    training = importlib.import_module("engine.training")
    step = torch.optim.AdamW.step
    seen = []

    def stepped(self, *args, **kwargs):
        parameters = self.param_groups[0]["params"]
        seen.append(([parameter.detach().clone() for parameter in parameters], [parameter.grad.clone() for parameter in parameters]))
        return step(self, *args, **kwargs)

    monkeypatch.setattr(torch.optim.AdamW, "step", stepped)
    monkeypatch.setattr(training.Trainer, "micro_step", lambda self, batch: sum(parameter.sum() for parameter in self.injection.parameters()))
    trained(make_run, "anchored", lora__anchor_weight=3.0, training__grad_accumulation=2)
    values, grads = seen[1]
    lora = importlib.import_module("engine.lora")
    toy_params = [value.clone().requires_grad_(True) for value in values]
    norm = sum(lora._squared_product_norm(up, down) for down, up in zip(toy_params[0::2], toy_params[1::2]))
    expected = torch.autograd.grad(3.0 * norm, toy_params)
    for grad, extra in zip(grads, expected):
        torch.testing.assert_close(grad, torch.ones_like(grad) + extra)


def test_with_a_loss_mask_of_zero_the_loss_of_an_image_is_the_mean_error_inside_its_face_box(make_run, monkeypatch):
    adapter = importlib.import_module("engine.families").get("moss_image")
    target = type(adapter).target

    def shifted(self, latents, noise):
        found = target(self, latents, noise).clone()
        found[..., :1, :1] += 30.0
        return found

    monkeypatch.setattr(type(adapter), "target", shifted)
    run_dir = with_faces(make_run("boxed", training__max_steps=2, training__loss_mask=0.0, dataset__flip=False))
    assert run(run_dir) == 0
    losses = [json.loads(line)["loss"] for line in (run_dir / "loss.jsonl").read_text(encoding="utf-8").splitlines()]
    assert losses
    assert all(800 < loss < 1000 for loss in losses)
