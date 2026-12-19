# Preset Editor: development

What is left to do, how to run the tests, and the changes of each version in detail. How the repository is laid out, tested and released is in [dev/README.md](../../dev/README.md).

## What is left to do

- **Workarounds the core still calls for** (none of the matching suggestions has landed): `admin.presets.header-actions` is mounted by the Presets tab but not declared in the core's list of extension slots, and there is no `admin.presets.card.actions` slot, so the Edit… menu stays in the tab header; the linter does not check field types, so a preset that lints clean can still be refused by the loader at publish time and is then rolled back; `src.plugin_api.presets` has no `reload_presets()`, so the plugin reloads through `get_container().preset_template_loader.reload()`, the way the module's docstring names, while the core's own reload route still clears the catalogue before it loads it again; `content/presets/local` is still not a volume of the official Docker setup; Generate has no `?preset=<id>` parameter; the pipeline preview still needs every value the pipeline reads.
- **Host tooltips.** The plugin's own buttons still show their hints with a native `title`, where the host now uses its `Tooltip` and `IconButton` tooltips.
- **Page bundle.** The page is one bundle; the core's build can now split it on dynamic imports, which the workbench could use.
- **PotionUI 0.4.0.** The CI still runs on the core of `dev/core.ref` (0.3.0); 0.2.7 was checked against 0.4.0 with the Node suite, `tests/test_files.py` and the page build only. The `preset.yml` form has no field for `modes_unvalidated`, and the preset list shows no "Not validated" badge.
- **Not seen on screen yet.** The `display_only` select of the field inspector; the light theme beyond the preset list and its Edit… menu, and widths under 1024 px; drag and drop in the form builder, a zip import, Restore, the pipeline builder and the form preview of a published preset; the rollback of a preset whose field `type:` the loader refuses; the 0.2.2 description preview.

## Tests

The CI runs these suites against the core of `dev/core.ref` in this repository.

From the root of a core checkout that holds the plugin in `content/plugins/local/preset-editor` (`dev/scripts/sync-plugins.ps1 -Plugin preset-editor`) and its core-side tests in `tests/plugins/marketplace/`:

```bash
python -m pytest content/plugins/local/preset-editor/tests -n 4 -m "not requires_gpu and not requires_models and not gc_sensitive"
python -m pytest tests/plugins/marketplace/test_preset_editor_*.py -m "not requires_gpu and not requires_models and not gc_sensitive"
cd content/plugins/local/preset-editor && node --test "frontend/src/lib/*.test.js"
```

The Node tests include a check of every form, fragment and pipeline of the core's `content/presets/` against the builders; it is skipped when the plugin is not inside a core checkout.

## Changes in detail

### What changed in 0.2.7

- **`display_only`.** PotionUI 0.4.0 adds `display_only: true` to a form field that no pipeline reads, and its lint asks for it on such a field. The form builder of 0.2.6 reported it as an unknown attribute and kept Save off. It is now a field key like `full_width`, `true` or `false`, with its own select in the field inspector.
- **`modes_unvalidated`.** PotionUI 0.4.0 lists in `preset.yml` the modes not yet run on real weights, and its lint refuses an id there that `modes:` does not list. Removing a mode left its id in that list, so the draft could no longer be published. The removal now takes the id out of both lists, and drops `modes_unvalidated` when it becomes empty.

### What changed in 0.2.6

- **Pointers the builder did not check.** The read-only view of a `pipeline_from:` mode now reads the `pipeline.yml` it names and reports, as the core does, a target that is itself a pointer and a target that does not parse; in 0.2.5 only the core's lint reported them.
- **Deleting a file that another file names.** The text editor's Delete removed the only `modes/<mode>/pipeline.yml` that a `pipeline_from:` line names, or a fragment that a `{{ paths.preset }}/…` path loads, and the lint then refused the draft. The editor now asks the server before the confirmation, and the server refuses such a deletion with a 409 that lists those files, as it does for the removal of a mode. A path in a YAML comment does not count. The refusal stays on screen, one line per file, until it is closed.
- **One sentence per refusal.** A refused removal or deletion says which files take the pipeline and which load a file, in the singular when one file is named, for example `The mode video cannot be removed: modes/first_last/pipeline.yml takes its pipeline from it. Point it elsewhere, or remove that line, first.`
- **Removing a mode that `preset.yml` names.** PotionUI 0.2.0 checks the modes named in `preset.yml` (`vars.video_director.simple_modes`, `prompt_syntax`). Removing a mode named there was accepted and the lint then reported it. Before the confirmation, the workbench now asks the server what the removal leaves: the server lints a copy of the draft without the mode and lists the errors that the draft does not already have. Nothing is cleaned up for you. When that check cannot run, the confirmation of 0.2.5 still comes, and says so. A draft that holds a link is neither checked nor cut.
- **API keys.** On a PotionUI whose API keys the plugin cannot keep out, Preset Editor refuses every request and asks to be updated; on PotionUI 0.1.0, which has no API keys, it refuses a key itself.
- **Tests.** Every case that the builder refuses is compared with the core's own message; the Markdown parity test fails with what to do when the core's `markdown.ts` changes its import of `safeUrl`, and holds the entity-encoded colons (`javascript&#58;x` and others) that 0.2.4 linked; the save decision of the pipeline builder has its own test.

### What changed in 0.2.5

- **Modes that take the pipeline of another mode.** PotionUI 0.2.0 lets a mode's `pipeline.yml` be the single line `pipeline_from: <mode>`, as in the Text to Video, Image to Video and First to Last Frame modes of its MiniMax-H3 preset. The pipeline builder of 0.2.4 wrote such a file back with `pipeline: []` beside that line, which PotionUI refuses, so saving it broke the mode. The builder now opens it read-only and names the mode whose pipeline runs, and removing a mode that another mode names this way is refused.
- **Links in the description preview.** The preview follows the link rule of PotionUI 0.2.0 (`safeUrl`): an encoded `javascript:` link, a `data:` link, `//host` and a bare relative target are text, as in Admin → Presets.
- **API keys.** No route of the plugin accepts an API key, whatever its scope; a signed-in admin works as before.

### What changed in 0.2.4

- **Preset mirrors in the list.** The preset list and the Edit… menu no longer offer Edit, History, Delete or the zip export for a preset mirror, which the server refuses since 0.2.3: a mirror has no files of its own. The list marks it with a *mirror* pill whose hint names its source preset. Duplicate stays and copies the files of the source. The page tells a mirror by the `source_preset_id` that the core's admin preset list gives each preset; on a core without mirrors nothing changes.

### What changed in 0.2.3

- **Preset mirrors.** On a core where an admin can mirror a preset in Admin → Presets (a preset with its own id, name, cover, defaults and modes that reads the files of another one), Preset Editor refuses to delete, edit or export a mirror, and to publish a draft under the id of a mirror, with an error that names the source preset and points to Admin → Presets. In 0.2.2, deleting a mirror of a local preset removed the folder of its source, which went to the history. Duplicating a mirror copies the files of its source under the new id. On a core without mirrors nothing changes.
- **Deleting checks the folder first.** Before it uninstalls or removes anything, deleting a local preset checks that its folder is the one its origin names under `content/presets/local`, that no folder on the way there is a link, and that its `preset.yml` declares the id being deleted.
- **Restoring a version.** A version from the history is restored under the id its `preset.yml` declares. A source folder that 0.2.2 removed with a mirror is in the history under the mirror's id, which the preset list no longer shows: `GET /api/plugins/preset-editor/presets/<mirror id>/history` lists it, `POST .../history/<stamp>/restore` opens it as a draft of the source preset, and publishing that draft puts the folder back.
- **Name of an edit draft.** An edit draft takes the name written in `preset.yml`, not the display name an admin gave the preset.

### What changed in 0.2.2

- **Description preview like Admin → Presets.** The Markdown preview of `description.md` is now rendered by a copy of the core's `processMarkdown`, with its HTML and its classes. A single line break stays a line break instead of joining the lines, `####` and deeper headings stay plain text, GFM tables are rendered, and a relative link (`docs/guide.md`, `public/cover.webp`) is a link instead of its text. The Node tests compare the two renderers on the same inputs when the plugin sits in a core checkout, as in the CI.

### What changed in 0.2.1

- **Seen on screen.** The plugin was checked on a running instance of the pinned core, with its dark theme at 1440 and 1024 px: the buttons and the Edit… menu in the Presets tab header, with the zip of a local preset downloaded through the host client; the form builder on a copy of a preset with `files/form/` fragments and an include with vars; the form settings of a mode; adding and removing modes; the media thumbnails loaded as blobs; publishing without a restart, the history it keeps, and publishing from the Admin header; the `anchor` field on the tabs and sections of a form.
- **Description preview.** The Markdown preview of `description.md` renders an image line the way Admin → Presets does, as its `!` and its link text with no picture: PotionUI shows no image in a description.
- **List header.** The installation filter of the preset list keeps its own width, so the search, the filter and Refresh stay on one line.
- **Header buttons.** New Preset and Edit… in Admin → Presets are the host's `Button` in size `sm`, mounted through `HostUi` like the buttons of the Preset Editor page, so they take the size of Refresh catalog beside them.
- **Field tree of the form builder.** Pressing a node of the tree first saves the inspector field being typed in to the node it belongs to, then selects the node at once. The tree's drag and drop kept the focus in that field, so a value still being typed (an anchor, a label, a name) was lost, or written into the node just clicked: a `tabs` container could take the anchor of a tab, and a duplicate anchor then went unflagged. Selecting on the press also keeps the click when that save adds or removes a problem line above the tree, and each node gets an inspector of its own, so no field shows the value of the node before.
- **Zip of a local preset.** In the Edit… menu of Admin → Presets, the zip button of a preset shows a spinner and "Downloading…" while the archive is fetched; the other zip buttons and Edit… wait meanwhile, and the menu closes once the download is done.

### What changed in 0.2.0

- **Today's presets.** The form builder knows the keys a mode's `form.yml` gained since 0.0.15: `prompt` (required, optional or none), `prompt_label`, `prompt_placeholder` and `llm_guide` are form settings, `requirements` (the requirements of that mode alone) and `segment_templates` are edited as YAML. A `children:` include may be the mapping `{ file, vars }`: the builder accepts it, shows its file and lets you edit its vars, and a fields fragment may carry `{{ vars.name }}` placeholders in its defaults. The fragments under `files/form/` open in the builder (an option list there opens in the YAML view). A field whose `formula:` names a group that `preset.yml` does not declare in `formulas.groups` is flagged, since the core's lint refuses it and the draft cannot be published until it is declared. The pipeline builder no longer offers `cache:` on a pipe: the core dropped it and refuses it. A tab or a section may carry `anchor:` (core 0.1.0), the name plugin preset extensions use to add fields into it: the inspector edits it, and the builder flags an anchor on another type, one that is not lowercase letters, digits, `_` or `-`, and two tabs (or two sections) of a form with the same anchor, which the core refuses.
- **Modes.** Adding a mode suggests the mode names the core knows (`GET /api/presets/mode-labels`), the new ones included. Removing a mode is refused while another mode or a fragment loads one of its files through `{{ paths.preset }}/modes/<mode>/`, the way today's presets share a tab between modes; the message lists the citing files.
- **The host's authenticated client.** Every request goes through the client the host gives plugins: the page uses its `api` (`fetchRawFromApp`, `fetchRaw`, `download`), and the buttons in Admin → Presets build the same client on `window.__potionui.api`. No token is read from `localStorage` any more. Draft media load as blobs and the zip downloads go through `download`, so the plugin's routes that served them sit behind the admin dependency like the others, and the plugin's own reading of the core's media cookie is gone.
- **Core API.** A preset is found with `preset_template` and its installation read with `preset_install_state`, both exported by `src.plugin_api.presets`.
- **Tailwind.** The plugin uses only classes the host's build already compiles (tokens of the host, an inline style for one grid placement), so it renders on an instance whose frontend was built without it.
- **Windows.** A zip entry whose name holds a backslash is refused on every OS; Python turned it into a slash on Windows only.
