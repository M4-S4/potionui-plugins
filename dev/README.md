# Maintaining the PotionUI plugins

This page is for the people who develop, test and release the plugins of this repository. To install a plugin, read the [README at the root](../README.md).

This repository holds one folder per plugin, a catalogue (`plugins.json`) that lists them with their releases, a CI that tests them against a pinned PotionUI core, and a GitHub release for each plugin version.

Video Producer is developed in the M4-S4/PotionUI fork and imported here (see [Following the fork](#following-the-fork)); its page ships its own stylesheet (see [Tailwind classes](#tailwind-classes)). Preset Editor is developed here; [its notes](../preset-editor/docs/development.md#what-is-left-to-do) list what is left to do. Media Converter is developed here as well; it adds tools and no page, so it has no frontend and no dist. LoRA Trainer is in development here: it is not in the catalogue and has no release yet.

`dev/archive/` holds the older copies of `model-browser` and `deepseek-provider`, with their core-side tests and the design variants of Model Browser. Both plugins now live upstream, reworked, in PotionUI/PotionUI (`content/plugins/marketplace/`): install them from PotionUI itself. Nothing in `dev/archive/` is in the catalogue, the CI or the scripts' scope.

## Layout

At the root of the repository there are only the plugin folders, `dev/`, `.github/` and the files that must stay there: `plugins.json`, whose address every installed plugin keeps, `README.md`, `LICENSE`, `.gitignore` and `.gitattributes`.

| Path | What it holds |
|---|---|
| `<id>/` | A plugin: the folder that holds its `manifest.yml`, with its own `tests/`. |
| `plugins.json` | The catalogue. |
| `.github/workflows/` | `ci.yml` and `release.yml`. |
| `dev/core-tests/<id>/` | The tests of a plugin that need the internals of the core. They run from `tests/plugins/marketplace/` of a core checkout. |
| `dev/scripts/` | PowerShell tools (`common.ps1` and the scripts below), `catalogue.py` and the public hygiene check. |
| `dev/core.ref` | The core commit the CI and the releases build and test against. |
| `dev/core-refs/<plugin id>` | Another core commit for one plugin, used instead of `dev/core.ref` by its CI job and its releases. |
| `dev/scripts/core-ref.sh` | Prints the core commit of a plugin: its file in `dev/core-refs/`, else `dev/core.ref`. |
| `dev/githooks/` | The `pre-commit` hook that runs the public hygiene check (see [Day-to-day work](#day-to-day-work)). |
| `dev/archive/` | Plugins that moved upstream, kept for reference. |
| `dev/audit/` | `potion-audit`, an external API client that audits the default presets of an instance (see [its README](audit/README.md)). Not a plugin: outside the catalogue and the plugin jobs of the CI. The `audit` job of `ci.yml` runs its tests on Ubuntu and Windows, without the core. |
| `dev/.env.example` | The model of `.env.local`. |

Every text file is stored with LF line endings (`.gitattributes`), whatever `core.autocrlf` says.

## The pinned core

`dev/core.ref` holds the PotionUI commit that the CI and the releases check out from the official repository, PotionUI/PotionUI. Every core change that Video Producer needs is merged there, so it is a commit of its `master` branch: today the commit that the tag `v0.3.0` of release 0.3.0 names. Each catalogue entry states the PotionUI version it needs in `requires.core` (see [Catalogue](#catalogue)).

A plugin can have its own core commit in `dev/core-refs/<plugin id>`: its CI job and its releases then check out that one instead, through `dev/scripts/core-ref.sh`. LoRA Trainer needs PotionUI 0.4.0, so `dev/core-refs/lora-trainer` names the commit of that release; the other plugins stay on `dev/core.ref`.

## Day-to-day work

Copy `dev/.env.example` to `.env.local` at the root of the repository (ignored by git, never committed) and set `POTIONUI_SRC` to a PotionUI checkout. The scripts read it, or take `-PotionUISrc`:

- `dev/scripts/sync-plugins.ps1 [-Plugin <id>]` mirrors each plugin into `content/plugins/local/<id>` of the checkout, as a real folder (robocopy on Windows, rsync elsewhere).
- `dev/scripts/build-plugins.ps1 [-Plugin <id>] [-Local]` builds the frontend of a plugin with the core's toolchain (`scripts/build-plugins.mjs` of the core) and copies `frontend/dist` back here. `frontend/dist` is ignored by git for every plugin: the CI builds it and the releases carry it. The script installs the plugin toolchain (`npm install` in `content/plugins/`) when it is missing, but not the packages of the core's `frontend/`: for a plugin whose page ships a stylesheet, such as Video Producer, run `npm ci` in `frontend/` of the checkout first, or the build stops when it compiles the sheet. From the root of a core checkout that holds the plugin, `node scripts/build-plugins.mjs <id>` does the same build; it needs the packages of the core's `content/plugins/` and, for a page that ships a stylesheet, of its `frontend/` (`npm ci` in each).
- `dev/scripts/test-plugins.ps1 [-Plugin <id>]` runs the pytest suite of each plugin in its own process, from the checkout or in the container named by `POTIONUI_CONTAINER`.
- `dev/scripts/import-from-fork.ps1` brings Video Producer here from the fork (see [Following the fork](#following-the-fork)).

This repository is public, and no file in it names a folder of one machine. `dev/scripts/check-public-hygiene.py` reads every tracked file, or with `--staged` the staged files as the index holds them, or the files and folders it is given (a folder: its tracked files and its new files that git does not ignore). It refuses a path or an address that belongs to one machine or one account, lists the file, the line and the pattern of each finding, and exits with 1; the patterns are in the script (`PATTERNS`), and the same ones are in `video-producer/tests/test_public_hygiene.py`, for the plugin's own suite. A fake value that a test needs goes in `dev/scripts/public-hygiene-allow.txt`, one `<path><TAB><exact text>` line each; an entry whose text is no longer in its file fails the check too. `dev/scripts/test_check_public_hygiene.py` holds its self-tests (`python -B -m unittest discover -s dev/scripts -p "test_check_public_hygiene.py"`).

Activate the versioned hooks once in each clone, so that a commit whose staged files fail the check is refused. A clone that activated them before they moved to `dev/githooks` runs the same command again: git skips a hooks folder that does not exist without a word.

```bash
git config core.hooksPath dev/githooks
```

## Install by hand from a clone

Copy `<id>/` into `content/plugins/local/<id>` of the instance, then build its frontend (see [Day-to-day work](#day-to-day-work)); Media Converter has no frontend to build. Then click **Scan for Plugins** in **Admin › Plugins** and enable it. In a Docker container the folder is `/app/content/plugins/local/<id>`: bind-mount it, or copy it with `dev/scripts/potionui-docker.ps1 copy -Plugin <id>`.

## Following the fork

Video Producer is still developed in the M4-S4/PotionUI fork, under `content/plugins/marketplace/video-producer/`, which is what the fork's development instance and CI run. The plugin no longer needs the fork to run: every core change it relies on is in PotionUI/PotionUI, and its page ships its own stylesheet. Keeping the fork as its working copy is a working choice, until the plugin is developed here. `dev/scripts/import-from-fork.ps1` copies its current state from a checkout of the fork (`POTIONUI_SRC` or `-PotionUISrc`):

- `content/plugins/marketplace/video-producer/` to `video-producer/`, and `tests/plugins/marketplace/test_video_producer_*.py` to `dev/core-tests/video-producer/`, as a robocopy mirror: a file removed in the fork is removed here;
- never `node_modules`, `frontend/dist`, `__pycache__`, `.pytest_cache` nor `docs/screenshots`: the screenshots are kept here as WebP, and the references of `README.md` and `docs/user-guide.md` are pointed at the `.webp` files. A screenshot added in the fork is listed in a warning: convert it to WebP and add it by hand.

The script then runs `dev/scripts/check-public-hygiene.py` on `video-producer/` and `dev/core-tests/video-producer/` and stops with an error when a file fails (fix it in the fork, then import again), and shows `git status`. Review the changes with `git diff` and commit them.

## Tailwind classes

The build of the host's frontend compiles the Tailwind classes of the plugins that are on disk when it runs (it scans `content/plugins/*/*/frontend/src`). A plugin installed later, from a release or the catalogue on a Docker image for example, was not scanned: a class that neither the app nor the plugins bundled in the image use has no CSS there.

A page plugin therefore ships its own stylesheet. When `frontend/src/` holds `<Component>.css` next to the page component, the core's `scripts/build-plugins.mjs` compiles it into `frontend/dist/<Component>.css`, with the app's `frontend/tailwind.config.js` as a preset, over the plugin's own `frontend/src` only and without Tailwind's base styles; `@tailwind utilities;` is usually the whole file. The page route of the core loads that sheet with the page and confines every rule to the page element, so it follows the app's light and dark themes and touches nothing outside the page. Video Producer ships `frontend/src/VideoProducerPage.css`; Preset Editor ships none and relies on the host's classes. Compiling the sheet needs the packages of the core's `frontend/` (`npm ci` there), which the CI and the release workflows install.

The sheet does not reach content that a plugin renders outside its page element, such as a menu or a dialog moved to `document.body`: render those with the host components, which carry the app's own classes, or give their root the attribute `data-potionui-plugin` with the plugin id, which brings the sheet to the descendants of that root but not to the root itself. See "Shipping a stylesheet with a plugin page" in the core's `docs/plugin-api.md`.

## Catalogue

`plugins.json` is an object `{"schema": 1, "plugins": [...]}` with one entry per plugin hosted here and alive:

| Key | Value |
|---|---|
| `id`, `name`, `description`, `license` | As in the plugin's `manifest.yml`. |
| `version` | The `version` of `manifest.yml`. |
| `source` | `{"repository": "M4-S4/potionui-plugins", "path": "<id>"}`. |
| `requires` | `{"core": "<version or range>", "plugin_api": null}`. `core` is a PotionUI version or a PEP 440 version range, which the core compares with its own version when it reads the catalogue: a bare version means that version or later (`0.1.0` reads as `>=0.1.0`), and a core that does not match, or a value that is not a version, lists the plugin as incompatible. |
| `release` | `{"archive": "<URL of the zip>", "sha256": "<hex>"}`, or both `null` while the version has no release. |

`python dev/scripts/catalogue.py --check` checks the schema, that each plugin folder exists, and that each version, id and license equals its manifest's; the CI runs it. When the version of a manifest changes, change the entry's `version` too and set its `release` back to `null` until the new release exists.

## Releases

Push a tag `<id>-v<version>`, where `<version>` is the one of the plugin's `manifest.yml` (for example `video-producer-v0.1.0`). `.github/workflows/release.yml` then:

1. checks the tag against the manifest (`dev/scripts/catalogue.py --tag`);
2. builds the dist against the core of the plugin (`dev/core-refs/<plugin id>`, else `dev/core.ref`), after `npm ci` in its `content/plugins/` and `frontend/`, so that the zip carries the page stylesheet of a plugin that ships one;
3. packages `<id>-<version>.zip`, the plugin folder with its dist, when it has a frontend, without `tests/` and without `docs/screenshots/`, which the READMEs cite by their GitHub address, and writes its sha256 in `<id>-<version>.sha256`;
4. creates the GitHub release with both files.

Recording the release in the catalogue stays manual. Download the zip from the release, then run from the root of the repository:

```bash
python dev/scripts/catalogue.py --release <id> <id>-<version>.zip https://github.com/M4-S4/potionui-plugins/releases/download/<id>-v<version>/<id>-<version>.zip
```

and commit `plugins.json`. The command checks the zip (name, manifest version, dist present when the plugin has a frontend, no tests) before it writes the URL and the sha256.

## CI

`.github/workflows/ci.yml` runs on every push and pull request, on `ubuntu-latest`. Its `hygiene` job needs no core: it runs `dev/scripts/check-public-hygiene.py` on every tracked file, then the check's self-tests. Its `audit` job runs the tests of `dev/audit/` on Ubuntu and Windows. Next to them runs one job per plugin of its matrix (`video-producer`, `preset-editor`, `media-convert`, `lora-trainer`; each entry names the plugin's core-side test files and Node test globs, both empty for Media Converter, and says whether the plugin builds a dist; a plugin may also have its own core commit in `dev/core-refs/`, see [The pinned core](#the-pinned-core)). Each of these jobs:

1. checks the catalogue;
2. checks out PotionUI/PotionUI at the core commit of the plugin (`dev/core-refs/<plugin id>`, else `dev/core.ref`), installs Python 3.12 with the core's `requirements-ci.txt` (CPU-only torch) as the core's own `backend-tests.yml` does, and Node 24 with `npm ci` in `content/plugins/` and in `frontend/`, whose packages compile the stylesheet a plugin page ships;
3. copies its plugin into `content/plugins/local/` of the core with `dev/scripts/sync-plugins.ps1`, puts this repository's copy in place of the core's own `content/plugins/marketplace/<id>/` when the core has one (the fork's core has Video Producer there; PotionUI/PotionUI has none of the three plugins), and puts the plugin's core-side tests from `dev/core-tests/<id>/` in place of the core's copies in `tests/plugins/marketplace/`;
4. builds the dist and publishes it as the `<id>-dist` artifact of the run; Media Converter has no frontend, so its job builds nothing and publishes no dist;
5. runs the plugin's pytest suite and its core-side tests with the markers of the core's CI (`not requires_gpu and not requires_models and not gc_sensitive`), and its Node tests (`frontend/src/i18n/*.test.js` and `frontend/src/lib/*.test.js` for Video Producer, `frontend/src/lib/*.test.js` for Preset Editor; Media Converter has neither core-side tests nor Node tests).
6. copies the built plugin, without its `tests/`, into `content/plugins/marketplace/<id>/` of the core as well, then runs five of the core's own tests with the same markers: `tests/features/presets/test_mode_labels.py`, `tests/features/recipes/test_shipped_recipes_lint.py`, `tests/features/recipes/executors/test_fixture_form_reactions.py`, `tests/features/plugins/test_default_enabled.py` and `tests/platform/plugins/test_manifest_categories.py`. Most of them read only `content/plugins/marketplace/`, never `local/`, so this pass checks the plugin as a core that ships it would: every mode key of its presets has a plain name, its recipes pass the core's lint, it is not enabled by default, and its manifest has a current category. Preset Editor and Media Converter ship no preset and no recipe, so only the last two bite for them; `test_fixture_form_reactions.py` reads the core's own presets only. The steps before this one still see the plugin in `local/` only.

To add a plugin to the CI, add an entry to the matrix, with `dist: false` when the plugin has no frontend.
