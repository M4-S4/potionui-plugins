import argparse
import json
import math
import statistics
import sys
from pathlib import Path

IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
CAPTIONS_FILE = "captions.json"
PICTURES_AT_ONCE = 8
EXIT_PASSED, EXIT_FAILED, EXIT_UNUSABLE = 0, 1, 2
UNUSABLE_ERRORS = (OSError, ValueError, KeyError, TypeError)


def norm(vector):
    return math.sqrt(sum(value * value for value in vector))


def centroid(vectors):
    if not vectors:
        raise ValueError("no vectors to average")
    if len({len(vector) for vector in vectors}) != 1:
        raise ValueError("vectors have different lengths")
    mean = [sum(column) / len(vectors) for column in zip(*vectors)]
    length = norm(mean)
    if length == 0:
        raise ValueError("the mean vector is zero")
    return [value / length for value in mean]


def scores(vectors, reference):
    result = []
    for vector in vectors:
        length = norm(vector)
        if length == 0:
            raise ValueError("a zero vector has no direction")
        result.append(sum(a * b for a, b in zip(vector, reference)) / (length * norm(reference)))
    return result


def verdict(with_scores, without_scores, images_with, images_without, sigmas=3.0, minimum_faces=12):
    mean_with = statistics.fmean(with_scores) if with_scores else None
    mean_without = statistics.fmean(without_scores) if without_scores else None
    std_without = statistics.stdev(without_scores) if len(without_scores) > 1 else None
    computable = len(with_scores) > 1 and std_without is not None
    gain = mean_with - mean_without if computable else None
    threshold = sigmas * std_without if computable else None
    enough_faces = min(len(with_scores), len(without_scores)) >= minimum_faces
    return {
        "mean_with": mean_with,
        "mean_without": mean_without,
        "std_without": std_without,
        "gain": gain,
        "threshold": threshold,
        "faces_with": len(with_scores),
        "faces_without": len(without_scores),
        "images_with": images_with,
        "images_without": images_without,
        "enough_faces": enough_faces,
        "passed": bool(enough_faces and computable and gain >= threshold),
    }


def images_in(directory):
    return sorted(path for path in Path(directory).iterdir() if path.suffix.lower() in IMAGE_SUFFIXES)


def collect(directory, detect, embed):
    paths = images_in(directory)
    faces = detect([str(path) for path in paths]) if paths else []
    counts = {path: len(face) for path, face in zip(paths, faces)}
    found = [(path, face[0]["landmarks"]) for path, face in zip(paths, faces) if face]
    vectors = dict(zip((path for path, _ in found), embed([(str(path), landmarks) for path, landmarks in found]) if found else []))
    return {"images": [{"file": path.name, "vector": vectors.get(path), "faces": counts[path]} for path in paths]}


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))["images"]


def faces_of(path):
    return [entry["vector"] for entry in load(path) if entry["vector"] is not None]


def run_score(args):
    reference_vectors = faces_of(args.reference)
    reference = centroid(reference_vectors)
    with_images, without_images = load(args.with_file), load(args.without)
    result = verdict(
        scores(faces_of(args.with_file), reference),
        scores(faces_of(args.without), reference),
        len(with_images),
        len(without_images),
        args.sigmas,
        args.minimum_faces,
    )
    result["faces_reference"] = len(reference_vectors)
    print(json.dumps(result))
    return EXIT_PASSED if result["passed"] else EXIT_FAILED


class Unmanaged:
    def begin_generation(self, _generation):
        return None

    def begin_lease(self, _lease):
        return None

    def end_lease(self, _lease):
        return None

    def acquire(self, _key, _fingerprint, load, **_):
        return load()


def model_file(path):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"{path} is not a file")
    return path


def host_functions():
    from src.plugin_api.media import detect_faces, embed_faces

    return detect_faces, embed_faces


def file_functions(detector, embedder):
    from src.platform.util import face_boxes, face_identity

    detector, embedder = model_file(detector), model_file(embedder)
    return lambda images: face_boxes.detect(detector, images), lambda faces: face_identity.embed(Unmanaged(), embedder, faces)


def run_vectors(args):
    if (args.detector is None) != (args.embedder is None):
        raise ValueError("--detector and --embedder go together")
    detect, embed = host_functions() if args.detector is None else file_functions(args.detector, args.embedder)
    result = collect(args.images, detect, embed)
    Path(args.out).write_text(json.dumps(result), encoding="utf-8")
    print(json.dumps({"out": args.out, "images": len(result["images"]), "faces": sum(entry["vector"] is not None for entry in result["images"])}))
    return EXIT_PASSED


class Folder:
    def __init__(self, root):
        self.root = Path(root)

    def asset_dir(self, name):
        return self.root / name


def picture_function(root):
    from src.features.media_index.vision_embedder import SiglipVisionEmbedder

    embedder = SiglipVisionEmbedder(Folder(root), auto_download=False, model_lifecycle=Unmanaged())
    if not embedder.is_available():
        raise FileNotFoundError(f"no weights of {embedder.model_name} under {root}")
    return embedder.embed_images


def run_pictures(args):
    paths = images_in(args.images)
    embed = picture_function(args.models)
    vectors = [vector for start in range(0, len(paths), PICTURES_AT_ONCE) for vector in embed([str(path) for path in paths[start:start + PICTURES_AT_ONCE]])]
    Path(args.out).write_text(json.dumps({"images": [{"file": path.name, "vector": vector} for path, vector in zip(paths, vectors)]}), encoding="utf-8")
    print(json.dumps({"out": args.out, "images": len(vectors)}))
    return EXIT_PASSED


def run_boxes(args):
    from backend.dataset_versions import add_faces
    from src.platform.util import face_boxes

    detector, folder = model_file(args.detector), Path(args.dataset)
    captions = json.loads((folder / CAPTIONS_FILE).read_text(encoding="utf-8"))
    entries = [{name: value for name, value in entry.items() if name != "face"} for entry in captions["items"]]
    add_faces(entries, folder, lambda images: face_boxes.detect(detector, images, args.minimum_score))
    Path(args.out).write_text(json.dumps({**captions, "items": entries}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"out": args.out, "images": len(entries), "faces": sum("face" in entry for entry in entries)}))
    return EXIT_PASSED


def cosine(vector, reference):
    return scores([vector], reference)[0] if vector is not None and reference is not None else None


def run_coherence(args):
    images = load(args.vectors)
    reference = centroid([entry["vector"] for entry in images if entry["vector"] is not None])
    master = centroid(faces_of(args.master)) if args.master else None
    report = []
    for entry in images:
        to_set = cosine(entry["vector"], reference)
        kept = entry["faces"] == 1 and to_set is not None and to_set >= args.minimum_cosine
        report.append({"file": entry["file"], "faces": entry["faces"], "cosine": to_set, "master_cosine": cosine(entry["vector"], master), "kept": kept})
    kept = sum(image["kept"] for image in report)
    result = {"images": report, "kept": kept, "images_total": len(report), "enough": kept >= args.minimum_kept}
    print(json.dumps(result))
    return EXIT_PASSED if result["enough"] else EXIT_FAILED


def parser():
    root = argparse.ArgumentParser()
    commands = root.add_subparsers(dest="command", required=True)
    score = commands.add_parser("score")
    score.add_argument("--reference", required=True)
    score.add_argument("--with", dest="with_file", required=True)
    score.add_argument("--without", required=True)
    score.add_argument("--sigmas", type=float, default=3.0)
    score.add_argument("--minimum-faces", type=int, default=12)
    score.set_defaults(run=run_score)
    vectors = commands.add_parser("vectors")
    vectors.add_argument("--images", required=True)
    vectors.add_argument("--out", required=True)
    vectors.add_argument("--detector")
    vectors.add_argument("--embedder")
    vectors.set_defaults(run=run_vectors)
    pictures = commands.add_parser("pictures")
    pictures.add_argument("--images", required=True)
    pictures.add_argument("--models", required=True)
    pictures.add_argument("--out", required=True)
    pictures.set_defaults(run=run_pictures)
    boxes = commands.add_parser("boxes")
    boxes.add_argument("--dataset", required=True)
    boxes.add_argument("--detector", required=True)
    boxes.add_argument("--minimum-score", type=float, default=0.5)
    boxes.add_argument("--out", required=True)
    boxes.set_defaults(run=run_boxes)
    coherence = commands.add_parser("coherence")
    coherence.add_argument("--vectors", required=True)
    coherence.add_argument("--master")
    coherence.add_argument("--minimum-cosine", type=float, default=0.5)
    coherence.add_argument("--minimum-kept", type=int, default=15)
    coherence.set_defaults(run=run_coherence)
    return root


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        return args.run(args)
    except UNUSABLE_ERRORS as error:
        print(f"unusable input: {error}", file=sys.stderr)
        return EXIT_UNUSABLE


if __name__ == "__main__":
    raise SystemExit(main())
