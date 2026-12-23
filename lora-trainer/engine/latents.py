from dataclasses import replace
from functools import partial

from . import hardware
from .cache import fingerprint
from .caching import CachedEntries
from .data import bucket_size, load_pixels
from .errors import EngineError
from .protocol import CACHING_LATENTS
from .run_files import LATENT_KIND

PRESERVATION_AREA = "training.preservation_area"
LATENTS = "latents"


def preservation_area(config):
    return config.training.preservation_area if config.training.preservation else None


def preservation_bucket(config, bucket):
    area = preservation_area(config)
    if area is None or bucket[0] * bucket[1] <= area:
        return bucket
    try:
        return bucket_size(*bucket, config.buckets, area)
    except ValueError as error:
        raise EngineError("config", f"{PRESERVATION_AREA}: {error}", {"key": PRESERVATION_AREA}) from error


def _views(config, items):
    for position, item in enumerate(items):
        for flipped in (False, True) if config.dataset.flip else (False,):
            for bucket in dict.fromkeys((item.bucket, preservation_bucket(config, item.bucket))):
                yield position, flipped, bucket


def _encoded(adapter, vae, items, view):
    position, flipped, bucket = view
    pixels = load_pixels(replace(items[position], bucket=bucket), flipped)[None]
    return {LATENTS: adapter.encode_images(vae, pixels)[0].cpu()}


def cache_latents(config, adapter, items, root, device, journal, keeps_vae, between):
    journal.enter(CACHING_LATENTS)
    keys = {
        (position, flipped, bucket): fingerprint(
            LATENT_KIND, adapter.family, adapter.adapter_version, config.weights.vae.sha256, items[position].sha256, *bucket, flipped,
        )
        for position, flipped, bucket in _views(config, items)
    }
    cached = CachedEntries("latent", root / LATENT_KIND, keys, journal)
    vae = None
    if cached.missing or keeps_vae():
        vae = adapter.move(adapter.load_vae(config.weights.vae.path), device)
    cached.fill(partial(_encoded, adapter, vae, items), between)
    if keeps_vae():
        vae = adapter.move(vae, hardware.CPU)
        hardware.empty_cache(device)
    else:
        vae = None
        hardware.release(device)
    return {view: entry[LATENTS] for view, entry in cached.entries.items()}, vae
