from . import weights

RECOMMENDATIONS = "recommendations"


def _fields(items):
    for item in items or []:
        yield item
        if isinstance(item.children, list):
            yield from _fields(item.children)


def recommended_files(template, mode, fields) -> dict:
    found = {role: [] for role in fields}
    roles = {name: role for role, name in fields.items()}
    modes = getattr(template, "modes", None) or {}
    if mode not in modes:
        return found
    for form in modes[mode].forms:
        for item in _fields(form.fields):
            role = roles.get(item.name)
            if role is None:
                continue
            for entry in (item.configuration or {}).get(RECOMMENDATIONS) or []:
                sha256 = str(entry.get("sha256") or "").lower()
                file = {"name": entry.get("name"), "sha256": sha256}
                if sha256 and file not in found[role]:
                    found[role].append(file)
    return found


def fit(user, adapter, asked) -> dict:
    from src.plugin_api.presets import preset_template

    recipe = adapter.load_test
    files = recommended_files(preset_template(recipe.preset_id), recipe.mode, adapter.preset_fields)
    answer = {}
    for role, listed in files.items():
        fitting = adapter.companion_sha256.get(role)
        recommended = [file for file in listed if fitting is None or file["sha256"] in fitting]
        hashes = {file["sha256"] for file in recommended}
        ids = [model_id for model_id, sha256 in weights.hashes(user, role, asked.get(role, ())) if sha256 in hashes]
        answer[role] = {"files": [file["name"] for file in recommended], "recommended_ids": ids}
    return answer
