<script>
	import { onMount, tick, untrack } from 'svelte';
	import CheckFindings from './CheckFindings.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import ModelPicker from './ModelPicker.svelte';
	import PresetCards from './PresetCards.svelte';
	import RunOptions from './RunOptions.svelte';
	import RunSummary from './RunSummary.svelte';
	import { NO_OFFER, listModelFiles, offerModels, withCompanions } from '../lib/baseModels.js';
	import { fail, localStore } from '../lib/browser.js';
	import { createRun, findPresets, getLibraryItem, listSources, runPreflight } from '../lib/client.js';
	import { readTiming } from '../lib/estimate.js';
	import { createItemEditor } from '../lib/itemEditor.js';
	import { itemCounts } from '../lib/items.js';
	import { createThumbnails } from '../lib/media.js';
	import { BASE_MODEL, MODEL_ROLES, groupFindings, planOf } from '../lib/preflight.js';
	import { RECOMMENDED, presetCards, presetForm, presetOf, readBasis, readPresets, refreshed } from '../lib/presets.js';
	import { checkRecord, checked, isStale, launchBody, launchReady, refusedFindings, restoreCheck, savedChecks, startOf, verdictOf } from '../lib/runCheck.js';
	import { optionsOf } from '../lib/runForm.js';
	import { SHAPE_OPTIONS, startGroups, startOrigin, withOrigin } from '../lib/startFrom.js';

	let { api, admin, dataset, items = $bindable(), active, onLaunched } = $props();

	const datasetId = $derived(dataset.id);
	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const editor = createItemEditor({
		api: () => api,
		read: () => items,
		write: (changed) => (items = changed),
		style: () => report.captionStyle
	});

	let files = null;
	let offer = $state.raw(NO_OFFER);
	let chosen = $state(Object.fromEntries(MODEL_ROLES.map(({ role }) => [role, ''])));
	let form = $state(null);
	let sources = $state.raw([]);
	let startFrom = $state('');
	let presets = $state.raw([]);
	let basis = $state.raw(null);
	let timing = $state.raw(null);
	let card = $state.raw(null);
	let findings = $state(null);
	let check = $state.raw(null);
	let report = $state.raw(null);
	let refusal = $state('');
	let loadError = $state('');
	let busy = $state('');
	let loaded = $state(false);
	let kept = $state(false);
	let start = $state({ later: false, at: '', idleMinutes: 30 });

	const baseChoices = $derived(offer.files[BASE_MODEL.role] ?? []);
	const chosenBase = $derived(chosen[BASE_MODEL.role]);
	const base = $derived(baseChoices.find((model) => model.id === chosenBase) ?? null);
	const baseId = $derived(base?.id);
	const starts = $derived(startGroups(sources, chosenBase, (date) => date.toLocaleString()));
	const origin = $derived(startOrigin(sources, chosenBase, startFrom));
	const plan = $derived(withOrigin(planOf(chosen, base?.family ?? offer.family, base?.singleFile), origin));
	const options = $derived(form && optionsOf(form));
	const cards = $derived(presetCards(presets, dataset, origin, Boolean(base?.note), basis));
	const images = $derived(itemCounts(items).active);
	const preset = $derived(presetOf(form, presets, origin));
	const stale = $derived(isStale(check, plan, form, items));
	const ready = $derived(launchReady(check, plan, form, items));
	const flagged = $derived(report ? report.warnings.length + report.images.length : 0);
	const launchLabel = $derived(ready && flagged ? 'Launch anyway' : start.later ? 'Launch later' : 'Launch');
	const verdict = $derived(verdictOf({ refusal, stale, report, flagged, kept }));

	onMount(load);

	$effect(() => {
		if (baseId) untrack(() => useModel(base));
	});

	$effect(() => {
		if (active && images >= 0) untrack(() => loaded && refresh());
	});

	async function load() {
		const [startable, listed] = await Promise.all([listSources(api), listModelFiles(api, admin)]);
		const refused = [startable, listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		sources = startable.data ?? [];
		files = listed.data;
		await offerFor(null);
		loadError = offer.refusal;
		if (loadError) return;
		await restore();
		const usable = baseChoices.filter((choice) => !choice.reason);
		if (!chosenBase && usable.length === 1) chosen[BASE_MODEL.role] = usable[0].id;
		loaded = true;
	}

	async function refresh() {
		const startable = await listSources(api);
		if (!startable.ok) return fail(startable.error);
		sources = startable.data ?? [];
		await offerFor(offer.family);
		if (base) await useModel(base);
	}

	async function offerFor(family) {
		const offered = await offerModels(api, files, family);
		if (offered.refusal || refusal === offer.refusal) refusal = offered.refusal;
		offer = offered;
		Object.assign(chosen, withCompanions(chosen, offer.files));
	}

	function forgetCheck() {
		check = null;
		report = null;
	}

	async function useModel(model) {
		const moved = model.family && model.family !== offer.family;
		if (moved) {
			await offerFor(model.family);
			Object.assign(chosen, withCompanions({}, offer.files));
			forgetCheck();
		}
		const result = await findPresets(api, datasetId, { family: model.family ?? offer.family, memory_preset: model.preset });
		if (chosenBase !== model.id) return;
		if (!result.ok) {
			refusal = result.error.message;
			return;
		}
		const wanted = preset;
		presets = readPresets(result.data);
		basis = readBasis(result.data);
		timing = readTiming(result.data.timing);
		card = result.data.card;
		const same = presets.find(({ id }) => id === wanted);
		if (!form || moved) choosePreset(same ? wanted : RECOMMENDED);
		else if (same) form = refreshed(form, same, origin);
	}

	function choosePreset(id) {
		const found = presets.find((entry) => entry.id === id);
		if (found) form = presetForm(found, origin);
	}

	async function restore() {
		const restored = restoreCheck(savedChecks.read(localStore(), datasetId), items);
		if (restored?.family && restored.family !== offer.family) await offerFor(restored.family);
		if (!restored || !Object.entries(restored.chosen).every(([role, id]) => offer.files[role]?.some((choice) => choice.id === id))) return;
		if (restored.startFrom && !startOrigin(sources, restored.chosen[BASE_MODEL.role], restored.startFrom)) return;
		Object.assign(chosen, restored.chosen);
		startFrom = restored.startFrom;
		check = restored.check;
		form = check.form;
		report = restored.report;
		kept = true;
	}

	function chooseStart(id) {
		const used = preset;
		startFrom = id;
		if (presets.some((entry) => entry.id === used)) choosePreset(used);
		else if (form && origin) form = presetForm({ form }, origin);
	}

	async function runCheck() {
		const asked = plan;
		busy = 'Checking the images…';
		kept = false;
		refusal = '';
		const result = await runPreflight(api, datasetId, { ...asked, options: optionsOf(form) });
		busy = '';
		if (!result.ok) {
			forgetCheck();
			refusal = result.error.message;
			return;
		}
		check = checked(asked, result.data, items);
		form = check.form;
		report = groupFindings(result.data, items);
		savedChecks.write(localStore(), datasetId, checkRecord(asked, result.data, check));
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
			savedChecks.forget(localStore(), datasetId);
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

<section class="flex flex-col gap-4">
	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else}
		<div class="grid gap-4 lg:grid-cols-[minmax(0,1fr)_20rem]">
			<div class="flex min-w-0 flex-col gap-4">
				{#if report && (report.blocking.length || flagged)}
					<CheckFindings {report} {items} {thumbnails} {editor} bind:element={findings} />
				{/if}

				<ModelPicker {offer} bind:chosen {base} {starts} startFrom={origin ? startFrom : ''} onStart={chooseStart} />

				<PresetCards {cards} chosen={preset} {timing} onChoose={choosePreset} />

				{#if form}
					<RunOptions bind:form choices={offer.choices} fixed={origin ? SHAPE_OPTIONS : []} />
				{/if}
			</div>

			<RunSummary
				{options}
				{timing}
				{card}
				needs={base?.needs}
				freeMib={offer.freeVramMib}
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
