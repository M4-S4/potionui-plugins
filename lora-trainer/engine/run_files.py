from pathlib import Path

CONFIG_FILE = "config.yaml"
LOG_FILE = "engine.log"
CACHE_DIR = "cache"
TEXT_KIND = "text"
LATENT_KIND = "latents"
TEXT_CACHE = f"{CACHE_DIR}/{TEXT_KIND}"
LATENT_CACHE = f"{CACHE_DIR}/{LATENT_KIND}"
SAMPLES_DIR = "samples"
RENDERS_DIR = "renders"
PNG_SUFFIX = ".png"
FREE_LABEL = "free"
SEED_STRIDE = 1000003
SEED_LIMIT = 2**63


def cache_root(run_dir, config):
    return Path(config.cache_dir) if config.cache_dir else Path(run_dir) / CACHE_DIR


def sample_name(stem, label):
    return f"{stem}-{label}{PNG_SUFFIX}"


def sample_label(name, stem):
    prefix = f"{stem}-"
    if not (name.startswith(prefix) and name.endswith(PNG_SUFFIX)):
        return None
    label = name[len(prefix):-len(PNG_SUFFIX)]
    return int(label) if label.isascii() and label.isdigit() else None


def sample_seed(seeds, label):
    return (seeds[label % len(seeds)] + SEED_STRIDE * (label // len(seeds))) % SEED_LIMIT


def next_label(directory, stem, count):
    labels = [sample_label(path.name, stem) for path in Path(directory).glob(f"{stem}-*{PNG_SUFFIX}")]
    return max([count - 1, *(label for label in labels if label is not None)]) + 1


def free_label(directory, stem):
    index = 0
    while (Path(directory) / sample_name(stem, f"{FREE_LABEL}-{index}")).exists():
        index += 1
    return f"{FREE_LABEL}-{index}"


def render_dir(run_dir, checkpoint_path):
    directory = Path(run_dir) / RENDERS_DIR / Path(checkpoint_path).name
    directory.mkdir(parents=True, exist_ok=True)
    return directory
