<script>
	import { onMount, tick, untrack } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import FindingImage from './FindingImage.svelte';
	import FindingList from './FindingList.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import PresetCards from './PresetCards.svelte';
	import RunOptions from './RunOptions.svelte';
	import RunSummary from './RunSummary.svelte';
	import WorkflowSteps from './WorkflowSteps.svelte';
	import { FIELD, LABEL } from './field.js';
	import { createRun, findBaseModels, findPresets, getDataset, getLibraryItem, listItems, listModels, listSources, removeItem, runPreflight, setCaption, setItemState, setVariants } from '../lib/client.js';
	import { readTiming } from '../lib/estimate.js';
	import { confirm, toast } from '../lib/host.js';
	import { replaceItem, switchedState, withoutItems } from '../lib/items.js';
	import { createThumbnails } from '../lib/media.js';
	import {
		checkRecord,
		checked,
		choiceLabel,
		companionChoices,
		companionNote,
		familyLabel,
		fitToSteps,
		isStale,
		launchBody,
		launchReady,
		optionsOf,
		preselected,
		readBaseModels,
		refusedFindings,
		restoreCheck,
		savedChecks,
		startOf
	} from '../lib/newRun.js';
	import { RECOMMENDED, presetCards, presetForm, presetOf, readPresets } from '../lib/presets.js';
	import { SHAPE_OPTIONS, startGroups, startOrigin, withOrigin } from '../lib/startFrom.js';
	import { MODEL_ROLES, SINGLE_FILE_TYPE, groupFindings, modelChoices, planOf } from '../lib/preflight.js';
	import { datasetSteps } from '../lib/workflow.js';

	let { api, admin, datasetId, onBack, onLaunched } = $props();

	const [BASE, ...COMPANION_ROLES] = MODEL_ROLES;
	const host = () => window.__potionui;
	const storage = () => {
		try {
			return window.localStorage;
		} catch {
			return null;
		}
	};
	const fail = (error) => toast(host(), 'error', error.message);
	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));

	let dataset = $state.raw(null);
	let items = $state.raw([]);
	let choices = $state.raw({});
	let optionChoices = $state.raw(readBaseModels([], null).choices);
	let companions = $state.raw(readBaseModels([], null).companions);
	let freeVramMib = $state(null);
	let family = $state(null);
	let families = $state.raw([]);
	let lists = [];
	let chosen = $state(Object.fromEntries(MODEL_ROLES.map(({ role }) => [role, ''])));
	let form = $state(null);
	let sources = $state.raw([]);
	let startFrom = $state('');
	let presets = $state.raw([]);
	let timing = $state.raw(null);
	let card = $state.raw(null);
	let findings = $state(null);
	let check = $state.raw(null);
	let report = $state.raw(null);
	let refusal = $state('');
	let loadError = $state('');
	let busy = $state('');
	let kept = $state(false);
	let start = $state({ later: false, at: '', idleMinutes: 30 });

	const base = $derived(choices[BASE.role]?.find((model) => model.id === chosen[BASE.role]) ?? null);
	const baseId = $derived(base?.id);
	const startChoices = $derived(startGroups(sources, chosen[BASE.role], (date) => date.toLocaleString()));
	const origin = $derived(startOrigin(sources, chosen[BASE.role], startFrom));
	const plan = $derived(withOrigin(planOf(chosen, base?.family ?? family, base?.singleFile), origin));
	const shownFamily = $derived(familyLabel(families, base?.family ?? family));
	const options = $derived(form && optionsOf(form));
	const cards = $derived(dataset ? presetCards(presets, dataset, origin) : []);
	const preset = $derived(presetOf(form, presets, origin));
	const stale = $derived(isStale(check, plan, form, items));
	const ready = $derived(launchReady(check, plan, form, items));
	const companionsUsed = $derived(base?.singleFile ? [] : COMPANION_ROLES.map((entry) => ({
		...entry,
		file: choices[entry.role]?.find((choice) => choice.id === chosen[entry.role])?.label ?? '',
		note: companions[entry.role] ? companionNote(chosen[entry.role], choices[entry.role] ?? [], companions[entry.role]) : ''
	})));
	const companionsToSet = $derived(companionsUsed.some(({ file, note }) => !file || note));
	const flagged = $derived(report ? report.warnings.length + report.images.length : 0);
	const launchLabel = $derived(ready && flagged ? 'Launch anyway' : start.later ? 'Launch later' : 'Launch');
	const verdict = $derived.by(() => {
		if (refusal) return { tone: 'danger', text: refusal };
		if (stale) return { tone: 'warning', text: 'Something changed since the last check. Launch checks again.' };
		if (!report) return null;
		if (!report.canLaunch) return { tone: 'danger', text: 'The run cannot start yet. See what to fix on the page.' };
		if (flagged) return { tone: 'warning', text: 'The run can start, but the check found something to look at on the page.' };
		return { tone: 'success', text: kept ? 'Your last check found nothing, and nothing changed since.' : 'The check found nothing to fix.' };
	});

	onMount(load);

	$effect(() => {
		if (baseId) untrack(() => useModel(base));
	});

	async function load() {
		const [found, itemList, startable, ...listed] = await Promise.all([
			getDataset(api, datasetId),
			listItems(api, datasetId),
			listSources(api),
			...[...MODEL_ROLES.map(({ type }) => type), SINGLE_FILE_TYPE].map((type) => listModels(api, type, admin))
		]);
		const refused = [found, itemList, startable, ...listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		dataset = found.data;
		items = itemList.data ?? [];
		sources = startable.data ?? [];
		const [bases, ...others] = listed.map((result) => modelChoices(result.data));
		const wholes = others.pop();
		lists = [[...bases, ...wholes], ...others];
		await offer(null);
		chooseCompanions();
		await restore();
		const usable = choices[BASE.role].filter((choice) => !choice.reason);
		if (!chosen[BASE.role] && usable.length === 1) chosen[BASE.role] = usable[0].id;
	}

	async function offer(asked) {
		const ids = (index) => lists[index].map((choice) => choice.id);
		const compared = Object.fromEntries(COMPANION_ROLES.map(({ role }, index) => [`${role}_ids`, ids(index + 1)]));
		const offered = await findBaseModels(api, ids(0), asked ? { ...compared, family: asked } : compared);
		if (!offered.ok) refusal = offered.error.message;
		const read = readBaseModels(lists[0], offered.ok ? offered.data : null);
		optionChoices = read.choices;
		companions = read.companions;
		freeVramMib = read.freeVramMib;
		family = read.family;
		families = read.families;
		choices = Object.fromEntries(MODEL_ROLES.map(({ role }, index) => [role, index ? companionChoices(lists[index], read.companions[role]) : read.models]));
	}

	function chooseCompanions() {
		for (const { role } of COMPANION_ROLES) chosen[role] = preselected(choices[role]);
	}

	async function useModel(model) {
		const moved = model.family && model.family !== family;
		if (moved) {
			await offer(model.family);
			chooseCompanions();
			check = null;
			report = null;
		}
		const result = await findPresets(api, datasetId, { family: model.family ?? family, memory_preset: model.preset });
		if (chosen[BASE.role] !== model.id) return;
		if (!result.ok) {
			refusal = result.error.message;
			return;
		}
		const wanted = preset;
		presets = readPresets(result.data);
		timing = readTiming(result.data.timing);
		card = result.data.card;
		if (!form || moved) choosePreset(presets.some(({ id }) => id === wanted) ? wanted : RECOMMENDED);
	}

	function choosePreset(id) {
		const found = presets.find((entry) => entry.id === id);
		if (found) form = presetForm(found, origin);
	}

	async function restore() {
		const restored = restoreCheck(savedChecks.read(storage(), datasetId), items);
		if (restored?.family && restored.family !== family) await offer(restored.family);
		if (!restored || !Object.entries(restored.chosen).every(([role, id]) => choices[role]?.some((choice) => choice.id === id))) return;
		if (restored.startFrom && !startOrigin(sources, restored.chosen[BASE.role], restored.startFrom)) return;
		Object.assign(chosen, restored.chosen);
		startFrom = restored.startFrom;
		check = restored.check;
		form = check.form;
		report = restored.report;
		kept = true;
	}

	async function changed(request) {
		const result = await request;
		if (!result.ok) {
			fail(result.error);
			return false;
		}
		items = replaceItem(items, result.data);
		return true;
	}

	function caption(item, text) {
		return changed(setCaption(api, item.id, text, report.captionStyle));
	}

	function vary(item, texts) {
		return changed(setVariants(api, item.id, texts));
	}

	function switchState(item) {
		return changed(setItemState(api, item.id, switchedState(item)));
	}

	async function remove(item) {
		const sure = await confirm(host(), {
			title: 'Remove images',
			message: 'Remove this image from the dataset? The image stays where it came from.',
			variant: 'danger',
			confirmLabel: 'Remove'
		});
		if (!sure) return;
		const result = await removeItem(api, item.id);
		if (!result.ok) return fail(result.error);
		items = withoutItems(items, [item.id]);
	}

	function chooseStart(id) {
		const used = preset;
		startFrom = id;
		if (presets.some((entry) => entry.id === used)) choosePreset(used);
		else if (form && origin) form = fitToSteps({ ...form, ...origin.options }).form;
	}

	async function runCheck() {
		const asked = plan;
		busy = 'Checking the images…';
		kept = false;
		refusal = '';
		const result = await runPreflight(api, datasetId, { ...asked, options: optionsOf(form) });
		busy = '';
		if (!result.ok) {
			check = null;
			report = null;
			refusal = result.error.message;
			return;
		}
		check = checked(asked, result.data, items);
		form = check.form;
		report = groupFindings(result.data, items);
		savedChecks.write(storage(), datasetId, checkRecord(asked, result.data, check));
		if (flagged || !report.canLaunch) await showFindings();
	}

	async function showFindings() {
		await tick();
		findings?.scrollIntoView({ block: 'start', behavior: 'smooth' });
	}

	async function launch() {
		if (!ready) {
			await runCheck();
			if (!ready || flagged) return;
		}
		busy = 'Launching…';
		refusal = '';
		const result = await createRun(api, launchBody(datasetId, check, startOf(start)));
		busy = '';
		if (result.ok) {
			savedChecks.forget(storage(), datasetId);
			return onLaunched(result.data.id);
		}
		refusal = result.error.message;
		const refused = refusedFindings(result.error, items);
		if (refused) {
			check = null;
			report = { ...refused, captionStyle: report.captionStyle };
			await showFindings();
		}
	}
</script>

{#snippet modelField({ role, label, empty })}
	<label class={LABEL}>
		{label}
		<select class={FIELD} bind:value={chosen[role]}>
			<option value="">Choose a model</option>
			{#each choices[role] ?? [] as choice (choice.id)}
				<option value={choice.id} disabled={Boolean(choice.reason)}>{choiceLabel(choice)}</option>
			{/each}
		</select>
		{#if choices[role]?.length === 0}<span class="text-xs text-fg-subtle">{empty}</span>{/if}
	</label>
{/snippet}

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>Back to the dataset</ActionButton>
		<h1 class="min-w-0 flex-1 truncate text-lg font-semibold text-fg">{dataset ? `Train ${dataset.name}` : 'New run'}</h1>
		{#if dataset}<WorkflowSteps steps={datasetSteps(items, report?.captionStyle, true)} />{/if}
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if dataset}
		<div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
			<div class="flex min-w-0 flex-col gap-4">
				{#if report && (report.blocking.length || flagged)}
					<section bind:this={findings} class="flex scroll-mt-4 flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
						<h2 class="text-md font-semibold text-fg">What the check found</h2>
						<FindingList title="To fix before the run can start" tone="danger" messages={report.blocking} />
						<FindingList title="Good to know" tone="warning" messages={report.warnings} />
						{#if report.images.length}
							<div class="flex flex-col gap-2">
								<h3 class="text-sm font-semibold text-fg">Images to look at ({report.images.length})</h3>
								<ul class="flex flex-col gap-2">
									{#each report.images as entry (entry.itemId)}
										<FindingImage {entry} {items} {thumbnails} style={report.captionStyle} onCaption={caption} onVariants={vary} onSwitch={switchState} onRemove={remove} />
									{/each}
								</ul>
							</div>
						{/if}
					</section>
				{/if}

				<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
					<h2 class="text-md font-semibold text-fg">Which model do you train on?</h2>
					<div class="grid gap-3 sm:grid-cols-2">
						{@render modelField(BASE)}
						{#if startChoices.length}
							<label class={LABEL}>
								Start from
								<select class={FIELD} value={origin ? startFrom : ''} onchange={(event) => chooseStart(event.currentTarget.value)}>
									<option value="">The base model alone</option>
									{#each startChoices as run (run.id)}
										<optgroup label={run.label}>
											{#each run.checkpoints as checkpoint (checkpoint.id)}
												<option value={checkpoint.id}>{checkpoint.label}</option>
											{/each}
										</optgroup>
									{/each}
								</select>
								<span class="text-xs text-fg-subtle">{origin ? 'The run trains this LoRA further on this dataset, with its rank, alpha and adapter. Its steps count from 1.' : 'Or a LoRA you already trained on this base model, to train it further on this dataset.'}</span>
							</label>
						{/if}
					</div>
					{#if base && shownFamily}
						<p class="text-sm text-fg-muted">Model family: <span class="text-fg">{shownFamily}</span></p>
					{/if}
					{#if base && companionsUsed.length}
						<details open={companionsToSet}>
							<summary class="cursor-pointer text-sm text-fg-muted">
								{companionsToSet ? 'Text encoder and VAE: check these files' : 'Text encoder and VAE: the recommended files were found'}
							</summary>
							<div class="grid gap-3 pt-3 sm:grid-cols-2">
								{#each companionsUsed as entry (entry.role)}
									<div class="flex flex-col gap-1">
										{@render modelField(entry)}
										{#if entry.note}<span class="text-xs text-warning">{entry.note}</span>{/if}
									</div>
								{/each}
							</div>
						</details>
					{/if}
				</section>

				<PresetCards {cards} chosen={preset} {timing} onChoose={choosePreset} />

				{#if form}
					<RunOptions bind:form choices={optionChoices} fixed={origin ? SHAPE_OPTIONS : []} />
				{/if}
			</div>

			<RunSummary
				{options}
				{timing}
				{card}
				needs={base?.needs}
				freeMib={freeVramMib}
				disk={stale ? null : check?.disk}
				bind:start
				{busy}
				{launchLabel}
				canLaunch={Boolean(plan && form)}
				{verdict}
				onCheck={runCheck}
				onLaunch={launch}
			/>
		</div>
	{/if}
</section>
