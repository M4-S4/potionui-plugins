import pytest
import torch
from torch import nn
from torch.utils._python_dispatch import TorchDispatchMode

from engine.errors import EngineError
from engine.lora import COMPUTE_MODEL, KIND_LOKR, FusedQkvLora, LokrLinear, LoraLinear, Target, factorization, inject

IN_FEATURES = 6
OUT_FEATURES = 5
DIM = 4
RANK = 3
ALPHA = 6.0
SCALE = ALPHA / RANK


class OpaqueMap(nn.Module):
    def __init__(self, in_features, out_features, seed):
        super().__init__()
        generator = torch.Generator().manual_seed(seed)
        self.register_buffer("matrix", torch.randn(out_features, in_features, generator=generator))

    def forward(self, x):
        return x @ self.matrix.T


class Toy(nn.Module):
    def __init__(self):
        super().__init__()
        self.attention = nn.ModuleDict({"qkv": nn.Linear(IN_FEATURES, 3 * DIM)})
        self.proj = nn.Linear(3 * DIM, IN_FEATURES)
        self.layers = nn.ModuleList([nn.Linear(IN_FEATURES, IN_FEATURES), nn.Linear(IN_FEATURES, OUT_FEATURES)])

    def forward(self, x):
        hidden = self.proj(self.attention["qkv"](x))
        return self.layers[1](self.layers[0](hidden))


def toy_targets(toy):
    return [
        Target(toy.attention, "qkv", "fused_qkv", IN_FEATURES, 3 * DIM, ("attn.to_q", "attn.to_k", "attn.to_v")),
        Target(toy, "proj", "linear", 3 * DIM, IN_FEATURES, ("attn.proj",)),
        Target(toy.layers, "1", "linear", IN_FEATURES, OUT_FEATURES, ("layers.1",)),
    ]


def make_toy(seed=0):
    torch.manual_seed(seed)
    return Toy()


def make_input(seed=1, features=IN_FEATURES):
    return torch.randn(2, 7, features, generator=torch.Generator().manual_seed(seed))


def make_wrappers(base_factory=None):
    linear_base = base_factory(IN_FEATURES, OUT_FEATURES) if base_factory else nn.Linear(IN_FEATURES, OUT_FEATURES)
    fused_base = base_factory(IN_FEATURES, 3 * DIM) if base_factory else nn.Linear(IN_FEATURES, 3 * DIM)
    return [
        LoraLinear(linear_base, IN_FEATURES, OUT_FEATURES, RANK, ALPHA),
        FusedQkvLora(fused_base, IN_FEATURES, DIM, RANK, ALPHA),
    ]


def pairs_of(wrapper):
    if isinstance(wrapper, FusedQkvLora):
        return [wrapper.q, wrapper.k, wrapper.v]
    return [wrapper]


def fill_up(wrapper, seed=2):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for pair in pairs_of(wrapper):
            pair.up.weight.copy_(torch.randn(pair.up.weight.shape, generator=generator))


def expected_output(wrapper, x):
    delta = torch.cat([pair.up(pair.down(x)) for pair in pairs_of(wrapper)], dim=-1)
    return wrapper.base(x) + SCALE * delta


def test_a_fresh_wrapper_returns_exactly_the_output_of_its_base():
    x = make_input()
    for wrapper in make_wrappers():
        torch.testing.assert_close(wrapper(x), wrapper.base(x), rtol=0, atol=0)


def test_a_wrapper_adds_the_scaled_product_of_up_and_down_to_the_base_output():
    x = make_input()
    for wrapper in make_wrappers():
        fill_up(wrapper)
        with torch.no_grad():
            torch.testing.assert_close(wrapper(x), expected_output(wrapper, x))


def test_backward_trains_up_first_then_both_and_never_touches_the_base():
    x = make_input()
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    toy(x).square().sum().backward()
    for wrapper in (toy.attention["qkv"], toy.proj, toy.layers[1]):
        for pair in pairs_of(wrapper):
            assert pair.up.weight.grad.abs().sum() > 0
            assert pair.down.weight.grad.abs().sum() == 0
        for parameter in wrapper.base.parameters():
            assert parameter.requires_grad is False
            assert parameter.grad is None
        fill_up(wrapper)
    for parameter in injection.parameters():
        parameter.grad = None
    toy(x).square().sum().backward()
    for parameter in injection.parameters():
        assert torch.isfinite(parameter.grad).all()
        assert parameter.grad.abs().sum() > 0


def test_a_bfloat16_base_keeps_its_dtype_with_and_without_autocast_while_lora_stays_float32():
    for wrapper in make_wrappers():
        wrapper.base.to(torch.bfloat16)
        fill_up(wrapper)
        assert wrapper(make_input().to(torch.bfloat16)).dtype == torch.bfloat16
        with torch.autocast("cpu", dtype=torch.bfloat16):
            assert wrapper(make_input()).dtype == torch.bfloat16
        for pair in pairs_of(wrapper):
            assert pair.down.weight.dtype == torch.float32
            assert pair.up.weight.dtype == torch.float32


def test_changing_only_pair_k_of_a_fused_wrapper_changes_only_the_k_slice():
    x = make_input()
    wrapper = make_wrappers()[1]
    fill_up(wrapper)
    with torch.no_grad():
        before = wrapper(x)
        wrapper.k.up.weight.add_(1.0)
        after = wrapper(x)
    torch.testing.assert_close(after[..., :DIM], before[..., :DIM], rtol=0, atol=0)
    torch.testing.assert_close(after[..., 2 * DIM :], before[..., 2 * DIM :], rtol=0, atol=0)
    assert not torch.equal(after[..., DIM : 2 * DIM], before[..., DIM : 2 * DIM])
    for pair in pairs_of(wrapper):
        assert pair.down.weight.shape == (RANK, IN_FEATURES)
        assert pair.up.weight.shape == (DIM, RANK)


def test_inject_exports_exactly_down_up_and_alpha_for_every_stem_as_detached_cpu_float32():
    toy = make_toy()
    state = inject(toy_targets(toy), RANK, ALPHA).state_dict()
    shapes = {
        "attn.to_q": (IN_FEATURES, DIM),
        "attn.to_k": (IN_FEATURES, DIM),
        "attn.to_v": (IN_FEATURES, DIM),
        "attn.proj": (3 * DIM, IN_FEATURES),
        "layers.1": (IN_FEATURES, OUT_FEATURES),
    }
    expected_keys = {f"{stem}.{suffix}" for stem in shapes for suffix in ("lora_down.weight", "lora_up.weight", "alpha")}
    assert set(state) == expected_keys
    for stem, (in_features, out_features) in shapes.items():
        assert state[f"{stem}.lora_down.weight"].shape == (RANK, in_features)
        assert state[f"{stem}.lora_up.weight"].shape == (out_features, RANK)
        assert state[f"{stem}.alpha"].shape == ()
        assert state[f"{stem}.alpha"].item() == ALPHA
    for tensor in state.values():
        assert tensor.dtype == torch.float32
        assert tensor.device.type == "cpu"
        assert tensor.requires_grad is False
    assert isinstance(toy.attention["qkv"], FusedQkvLora)
    assert isinstance(toy.proj, LoraLinear)
    assert isinstance(toy.layers[1], LoraLinear)


def test_the_exported_state_is_a_copy_that_does_not_follow_later_training():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    state = injection.state_dict()
    fill_up(toy.proj)
    assert torch.equal(state["attn.proj.lora_up.weight"], torch.zeros(IN_FEATURES, RANK))


def test_a_saved_state_loaded_into_a_fresh_identical_model_gives_the_same_outputs():
    x = make_input()
    trained = make_toy()
    injection = inject(toy_targets(trained), RANK, ALPHA)
    for wrapper in (trained.attention["qkv"], trained.proj, trained.layers[1]):
        fill_up(wrapper)
    fresh = make_toy()
    torch.manual_seed(99)
    inject(toy_targets(fresh), RANK, ALPHA).load_state_dict(injection.state_dict())
    with torch.no_grad():
        torch.testing.assert_close(fresh(x), trained(x), rtol=0, atol=0)


@pytest.mark.parametrize(
    ("change", "key"),
    [
        (lambda state: state.pop("attn.to_k.lora_up.weight"), "attn.to_k.lora_up.weight"),
        (lambda state: state.update({"attn.to_k.lora_mid.weight": torch.zeros(1)}), "attn.to_k.lora_mid.weight"),
        (lambda state: state.update({"layers.1.lora_down.weight": torch.zeros(RANK + 1, IN_FEATURES)}), "layers.1.lora_down.weight"),
        (lambda state: state.update({"attn.proj.alpha": torch.tensor(ALPHA + 1.0)}), "attn.proj.alpha"),
    ],
    ids=["missing", "unexpected", "wrong_shape", "other_alpha"],
)
def test_a_strict_load_refuses_a_bad_state_naming_the_key_and_loads_nothing(change, key):
    source = make_toy()
    source_injection = inject(toy_targets(source), RANK, ALPHA)
    for wrapper in (source.attention["qkv"], source.proj, source.layers[1]):
        fill_up(wrapper)
    state = source_injection.state_dict()
    change(state)
    target = make_toy()
    target_injection = inject(toy_targets(target), RANK, ALPHA)
    before = target_injection.state_dict()
    with pytest.raises(EngineError) as raised:
        target_injection.load_state_dict(state)
    assert raised.value.error_class == "weights"
    assert key in raised.value.message
    after = target_injection.state_dict()
    for name, tensor in before.items():
        assert torch.equal(after[name], tensor)


def test_remove_puts_every_original_child_back_and_can_be_called_twice():
    x = make_input()
    toy = make_toy()
    originals = (toy.attention["qkv"], toy.proj, toy.layers[1])
    with torch.no_grad():
        reference = toy(x)
    injection = inject(toy_targets(toy), RANK, ALPHA)
    for wrapper in (toy.attention["qkv"], toy.proj, toy.layers[1]):
        fill_up(wrapper)
    injection.remove()
    injection.remove()
    assert all(restored is original for restored, original in zip((toy.attention["qkv"], toy.proj, toy.layers[1]), originals))
    with torch.no_grad():
        torch.testing.assert_close(toy(x), reference, rtol=0, atol=0)


@pytest.mark.parametrize(
    "bad_target",
    [
        lambda toy: Target(toy.layers, "0", "linear", IN_FEATURES, IN_FEATURES, ("attn.proj",)),
        lambda toy: Target(toy.layers, "0", "conv", IN_FEATURES, IN_FEATURES, ("layers.0",)),
        lambda toy: Target(toy.layers, "0", "fused_qkv", IN_FEATURES, 3 * DIM + 1, ("a", "b", "c")),
    ],
    ids=["duplicate_stem", "unknown_kind", "fused_not_multiple_of_three"],
)
def test_inject_refuses_a_bad_target_and_replaces_nothing(bad_target):
    toy = make_toy()
    originals = (toy.attention["qkv"], toy.proj, toy.layers[0], toy.layers[1])
    with pytest.raises(ValueError):
        inject([*toy_targets(toy), bad_target(toy)], RANK, ALPHA)
    assert all(
        current is original
        for current, original in zip((toy.attention["qkv"], toy.proj, toy.layers[0], toy.layers[1]), originals)
    )


def test_both_wrappers_work_around_an_opaque_base_without_a_weight():
    x = make_input()
    for wrapper in make_wrappers(lambda in_features, out_features: OpaqueMap(in_features, out_features, seed=5)):
        assert not hasattr(wrapper.base, "weight")
        torch.testing.assert_close(wrapper(x), wrapper.base(x), rtol=0, atol=0)
        fill_up(wrapper)
        with torch.no_grad():
            torch.testing.assert_close(wrapper(x), expected_output(wrapper, x))
        wrapper(x).sum().backward()
        assert all(pair.up.weight.grad is not None for pair in pairs_of(wrapper))


def test_inject_and_to_place_only_the_lora_parameters_on_the_requested_device():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA, device="meta")
    assert len(injection.parameters()) == 10
    assert all(parameter.device.type == "meta" for parameter in injection.parameters())
    assert toy.proj.base.weight.device.type == "cpu"
    other = make_toy()
    moved = inject(toy_targets(other), RANK, ALPHA)
    moved.to("meta")
    assert all(parameter.device.type == "meta" for parameter in moved.parameters())
    assert other.proj.base.weight.device.type == "cpu"


def direct_squared_norm(wrapper):
    return sum(((SCALE * pair.up.weight @ pair.down.weight) ** 2).sum() for pair in pairs_of(wrapper))


def test_the_squared_norm_of_a_wrapper_is_the_squared_frobenius_norm_of_its_scaled_delta_matrix():
    for wrapper in make_wrappers():
        fill_up(wrapper)
        with torch.no_grad():
            torch.testing.assert_close(wrapper.squared_norm(), direct_squared_norm(wrapper))


def test_a_fresh_injection_has_a_zero_norm_and_its_norm_after_training_sums_every_wrapper():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    assert injection.squared_norm().item() == 0.0
    wrappers = [toy.attention["qkv"], toy.proj, toy.layers[1]]
    for seed, wrapper in enumerate(wrappers, 3):
        fill_up(wrapper, seed)
    with torch.no_grad():
        torch.testing.assert_close(injection.squared_norm(), sum(direct_squared_norm(wrapper) for wrapper in wrappers))


def test_the_gradient_of_the_norm_pulls_every_trained_matrix_toward_a_smaller_delta():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    for seed, wrapper in enumerate([toy.attention["qkv"], toy.proj, toy.layers[1]], 3):
        fill_up(wrapper, seed)
    before = injection.squared_norm().item()
    injection.squared_norm().backward()
    with torch.no_grad():
        for parameter in injection.parameters():
            assert parameter.grad is not None
            parameter -= 1e-3 * parameter.grad
    assert injection.squared_norm().item() < before


@pytest.mark.parametrize(
    ("sigma", "minimum", "kept"),
    [(1.0, 1, 1), (0.0, 1, RANK), (0.5, 1, 2), (0.99, 2, 2), (0.01, 2, 2), (0.0, RANK, RANK)],
)
def test_the_rank_mask_keeps_the_minimum_rank_at_full_noise_and_the_full_rank_at_no_noise(sigma, minimum, kept):
    from engine.lora import rank_mask

    mask = rank_mask(torch.tensor(sigma), RANK, minimum)
    assert mask.tolist() == [1.0] * kept + [0.0] * (RANK - kept)


def test_a_rank_limited_wrapper_adds_only_the_first_ranks_of_every_pair():
    from engine.lora import rank_mask

    x = make_input()
    for wrapper in make_wrappers():
        fill_up(wrapper)
        wrapper.mask = rank_mask(torch.tensor(1.0), RANK, 1)
        with torch.no_grad():
            first = torch.cat([pair.up.weight[:, :1] @ pair.down.weight[:1] for pair in pairs_of(wrapper)])
            torch.testing.assert_close(wrapper(x), wrapper.base(x) + SCALE * x @ first.T)


def test_limiting_the_rank_of_an_injection_reaches_every_wrapper_and_none_clears_it():
    from engine.lora import rank_mask

    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    wrappers = [toy.attention["qkv"], toy.proj, toy.layers[1]]
    for seed, wrapper in enumerate(wrappers, 3):
        fill_up(wrapper, seed)
    x = make_input()
    with torch.no_grad():
        full = toy(x)
        injection.limit_rank(rank_mask(torch.tensor(1.0), RANK, 1))
        assert all(torch.equal(wrapper.mask, torch.tensor([1.0, 0.0, 0.0])) for wrapper in wrappers)
        assert not torch.allclose(toy(x), full)
        injection.limit_rank(None)
        assert all(wrapper.mask is None for wrapper in wrappers)
        torch.testing.assert_close(toy(x), full)


def test_a_disabled_injection_gives_the_base_output_and_is_enabled_again_after_the_block_even_on_error():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    for seed, wrapper in enumerate([toy.attention["qkv"], toy.proj, toy.layers[1]], 3):
        fill_up(wrapper, seed)
    x = make_input()
    with torch.no_grad():
        trained = toy(x)
        injection.remove()
        base = toy(x)
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA)
    for seed, wrapper in enumerate([toy.attention["qkv"], toy.proj, toy.layers[1]], 3):
        fill_up(wrapper, seed)
    with torch.no_grad(), pytest.raises(RuntimeError):
        with injection.disabled():
            torch.testing.assert_close(toy(x), base, rtol=0, atol=0)
            raise RuntimeError("inside")
    with torch.no_grad():
        torch.testing.assert_close(toy(x), trained, rtol=0, atol=0)


LOKR_IN, LOKR_OUT, LOKR_FACTOR = 12, 8, 4


def lokr_wrapper(base=None, rank=RANK, factor=LOKR_FACTOR):
    return LokrLinear(base or nn.Linear(LOKR_IN, LOKR_OUT), LOKR_IN, LOKR_OUT, rank, ALPHA, factor)


def trained(wrapper, seed=5):
    generator = torch.Generator().manual_seed(seed)
    with torch.no_grad():
        for parameter in wrapper.pair.parameters():
            parameter.copy_(torch.randn(parameter.shape, generator=generator))
    return wrapper


def kron_delta(wrapper):
    pair = wrapper.pair
    return torch.kron(pair.w1, pair.w2_a @ pair.w2_b) * wrapper.scale


@pytest.mark.parametrize(("dimension", "factor", "pair"), [(12, 4, (3, 4)), (8, 4, (2, 4)), (8, -1, (2, 4)), (7, 4, (1, 7)), (3072, 16, (16, 192))])
def test_factorization_splits_a_dimension_into_a_small_and_a_large_factor(dimension, factor, pair):
    assert factorization(dimension, factor) == pair


def test_a_fresh_lokr_wrapper_returns_its_base_output_and_a_trained_one_adds_the_scaled_kronecker_delta():
    wrapper = lokr_wrapper()
    x = make_input(features=LOKR_IN)
    torch.testing.assert_close(wrapper(x), wrapper.base(x), atol=0, rtol=0)

    trained(wrapper)

    expected = wrapper.base(x) + x @ kron_delta(wrapper).T
    torch.testing.assert_close(wrapper(x), expected, atol=1e-5, rtol=1e-5)
    assert wrapper.scale == ALPHA / RANK


def test_the_first_lokr_step_trains_the_zero_side_and_never_the_base():
    wrapper = lokr_wrapper()
    wrapper.base.requires_grad_(False)
    wrapper(make_input(features=LOKR_IN)).square().sum().backward()

    assert wrapper.pair.w2_a.grad.abs().sum() > 0
    assert wrapper.base.weight.grad is None


def test_the_rank_of_the_lokr_side_is_capped_by_its_smaller_dimension_and_scales_alpha_by_it():
    wrapper = lokr_wrapper(rank=64)

    assert wrapper.pair.w2_b.shape[0] == 4 and wrapper.scale == ALPHA / 4


def test_the_squared_norm_of_a_lokr_wrapper_is_the_squared_frobenius_norm_of_its_delta():
    wrapper = trained(lokr_wrapper())

    torch.testing.assert_close(wrapper.squared_norm(), kron_delta(wrapper).square().sum(), atol=1e-3, rtol=1e-5)


def test_a_lokr_injection_keeps_plain_pairs_on_fused_targets_and_exports_lycoris_keys_elsewhere():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA, kind=KIND_LOKR, factor=2)

    state = injection.state_dict()

    assert isinstance(toy.proj, LokrLinear) and isinstance(toy.attention["qkv"], FusedQkvLora)
    assert sorted(key for key in state if key.startswith("attn.proj")) == ["attn.proj.alpha", "attn.proj.lokr_w1", "attn.proj.lokr_w2_a", "attn.proj.lokr_w2_b"]
    assert "attn.to_q.lora_down.weight" in state and "layers.1.lora_up.weight" not in state
    assert {parameter.data_ptr() for parameter in injection.parameters()} == {
        parameter.data_ptr() for module in (toy.proj, toy.layers[1], toy.attention["qkv"]) for name, parameter in module.named_parameters() if not name.startswith("base")
    }


def test_a_lokr_state_loaded_into_a_fresh_model_gives_the_same_outputs():
    toy = make_toy()
    injection = inject(toy_targets(toy), RANK, ALPHA, kind=KIND_LOKR, factor=2)
    for _target, _original, wrapper in injection._entries:
        trained(wrapper) if isinstance(wrapper, LokrLinear) else None
    x = make_input()
    fresh = make_toy()
    loaded = inject(toy_targets(fresh), RANK, ALPHA, kind=KIND_LOKR, factor=2)

    loaded.load_state_dict(injection.state_dict())

    torch.testing.assert_close(fresh(x), toy(x), atol=0, rtol=0)


def test_a_rank_mask_limits_the_inner_rank_of_a_lokr_wrapper():
    wrapper = trained(lokr_wrapper())
    x = make_input(features=LOKR_IN)
    wrapper.mask = torch.tensor([1.0, 0.0, 0.0])
    pair = wrapper.pair

    expected = wrapper.base(x) + x @ (torch.kron(pair.w1, pair.w2_a[:, :1] @ pair.w2_b[:1]) * wrapper.scale).T

    torch.testing.assert_close(wrapper(x), expected, atol=1e-5, rtol=1e-5)


class Activations(TorchDispatchMode):
    def __init__(self):
        super().__init__()
        self.widest = torch.bfloat16

    def __torch_dispatch__(self, func, types, args=(), kwargs=None):
        output = func(*args, **(kwargs or {}))
        if isinstance(output, torch.Tensor) and output.dtype == torch.float32 and output.dim() == make_input().dim():
            self.widest = torch.float32
        return output


def in_model_precision(wrapper):
    wrapper.compute = COMPUTE_MODEL
    return wrapper


def gradients(wrapper, x):
    x = x.clone().requires_grad_()
    output = wrapper(x)
    target = torch.randn(output.shape, generator=torch.Generator().manual_seed(5))
    (output.float() - target).square().mean().backward()
    found = [output.detach().float(), x.grad.float()]
    for pair in pairs_of(wrapper):
        found += [pair.down.weight.grad.clone(), pair.up.weight.grad.clone()]
        pair.down.weight.grad = pair.up.weight.grad = None
    return found


@pytest.mark.parametrize("mask", [None, torch.tensor([1.0, 0.0, 1.0])])
def test_in_the_model_precision_a_float32_wrapper_gives_the_same_output_and_gradients(mask):
    x = make_input()
    for wrapper in make_wrappers():
        fill_up(wrapper)
        wrapper.mask = mask
        expected = gradients(wrapper, x)
        found = gradients(in_model_precision(wrapper), x)
        assert expected[2].abs().sum() > 0
        for tensor, reference in zip(found, expected, strict=True):
            torch.testing.assert_close(tensor, reference)


def test_in_the_model_precision_a_bfloat16_base_never_sees_a_float32_activation_and_the_lora_weights_stay_float32():
    for wrapper in make_wrappers():
        wrapper.base.to(torch.bfloat16)
        fill_up(wrapper)
        x = make_input().to(torch.bfloat16)
        expected = gradients(wrapper, x)
        in_model_precision(wrapper)
        with Activations() as seen:
            found = wrapper(x)
        assert seen.widest == torch.bfloat16
        assert found.dtype == torch.bfloat16
        for tensor, reference in zip(gradients(wrapper, x), expected, strict=True):
            torch.testing.assert_close(tensor, reference, rtol=0.05, atol=0.02)
        for pair in pairs_of(wrapper):
            assert (pair.down.weight.dtype, pair.up.weight.dtype) == (torch.float32, torch.float32)


def test_in_the_model_precision_a_fresh_or_disabled_wrapper_returns_exactly_the_output_of_its_base():
    x = make_input()
    for wrapper in map(in_model_precision, make_wrappers()):
        torch.testing.assert_close(wrapper(x), wrapper.base(x), rtol=0, atol=0)
        fill_up(wrapper)
        assert not torch.equal(wrapper(x), wrapper.base(x))
        wrapper.enabled = False
        torch.testing.assert_close(wrapper(x), wrapper.base(x), rtol=0, atol=0)


def test_an_injection_passes_the_precision_to_every_wrapper_and_exports_the_same_float32_weights():
    plain, fast = make_toy(), make_toy()
    torch.manual_seed(3)
    expected = inject(toy_targets(plain), RANK, ALPHA)
    torch.manual_seed(3)
    injection = inject(toy_targets(fast), RANK, ALPHA, compute=COMPUTE_MODEL)
    assert {wrapper.compute for wrapper in (fast.attention["qkv"], fast.proj, fast.layers[1])} == {COMPUTE_MODEL}
    state, reference = injection.state_dict(), expected.state_dict()
    assert state.keys() == reference.keys()
    assert all(torch.equal(state[key], reference[key]) for key in state)
    torch.testing.assert_close(fast(make_input()), plain(make_input()))
