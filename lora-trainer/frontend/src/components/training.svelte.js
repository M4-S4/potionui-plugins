import { untrack } from 'svelte';
import { NO_OFFER, familyLabel, listModelFiles, offerModels, withCompanions } from '../lib/baseModels.js';
import { fail, localStore } from '../lib/browser.js';
import { createRun, findPresets, listSources, runPreflight } from '../lib/client.js';
import { needsAt, readTiming } from '../lib/estimate.js';
import { PROSE, itemCounts } from '../lib/items.js';
import { BASE_MODEL, MODEL_ROLES, groupFindings, planOf } from '../lib/preflight.js';
import { RECOMMENDED, presetCards, presetForm, presetOf, readBasis, readPresets, refreshed } from '../lib/presets.js';
import { checkRecord, checked, isStale, launchBody, launchReady, launchStatus, refusedFindings, restoreCheck, savedChecks, startOf, verdictOf } from '../lib/runCheck.js';
import { optionsOf } from '../lib/runForm.js';
import { startGroups, startOrigin, withOrigin } from '../lib/startFrom.js';
import { storedText } from '../lib/storage.js';

export function createTraining({ api, isAdmin, getDataset, getItems, isActive, onFindings, onLaunched }) {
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
	let check = $state.raw(null);
	let report = $state.raw(null);
	let refusal = $state('');
	let loadError = $state('');
	let busy = $state('');
	let loaded = $state(false);
	let kept = $state(false);
	let start = $state({ later: false, at: '', idleMinutes: 30 });

	const datasetId = getDataset().id;
	const lastModel = storedText('lora-trainer:model-');
	const models = $derived(offer.files[BASE_MODEL.role] ?? []);
	const chosenBase = $derived(chosen[BASE_MODEL.role]);
	const base = $derived(models.find((model) => model.id === chosenBase) ?? null);
	const baseId = $derived(base?.id);
	const family = $derived(base ? familyLabel(offer.families, base.family) : '');
	const starts = $derived(startGroups(sources, chosenBase, (date) => date.toLocaleString()));
	const origin = $derived(startOrigin(sources, chosenBase, startFrom));
	const plan = $derived(withOrigin(planOf(chosen, base?.family ?? offer.family, base?.singleFile), origin));
	const options = $derived(form && optionsOf(form));
	const cards = $derived(presetCards(presets, getDataset(), origin, Boolean(base?.note), basis, form));
	const images = $derived(itemCounts(getItems()).active);
	const words = $derived([getDataset().recipe, getDataset().trigger_word, getDataset().class_word].join(' '));
	const preset = $derived(presetOf(form, presets, origin));
	const stale = $derived(isStale(check, plan, form, getItems()));
	const ready = $derived(launchReady(check, plan, form, getItems()));
	const flagged = $derived(report ? report.warnings.length + report.images.length : 0);
	const verdict = $derived(verdictOf({ refusal, stale, report, flagged, kept }));
	const counts = $derived(itemCounts(getItems(), base?.captionStyle ?? PROSE));
	const status = $derived(launchStatus({ busy, verdict, counts, base }));

	$effect(() => {
		if (baseId) untrack(() => useModel(base));
	});

	$effect(() => {
		if (isActive() && images >= 0) untrack(() => loaded && refresh());
	});

	let usedWords = getDataset() && untrack(() => words);
	$effect(() => {
		if (words === usedWords) return;
		usedWords = words;
		untrack(() => {
			forgetCheck();
			savedChecks.forget(localStore(), datasetId);
			if (base) useModel(base);
		});
	});

	async function load() {
		const [startable, listed] = await Promise.all([listSources(api), listModelFiles(api, isAdmin())]);
		const refused = [startable, listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		sources = startable.data ?? [];
		files = listed.data;
		await offerFor(null);
		loadError = offer.refusal;
		if (loadError) return;
		await restore();
		const usable = models.filter((choice) => !choice.reason);
		const known = lastModel.read(localStore(), datasetId);
		const wanted = usable.find(({ id }) => id === known) ?? (usable.length === 1 ? usable[0] : null);
		if (!chosenBase && wanted) chosen[BASE_MODEL.role] = wanted.id;
		loaded = true;
	}

	async function refresh() {
		const startable = await listSources(api);
		if (!startable.ok) return fail(startable.error);
		sources = startable.data ?? [];
		await offerFor(offer.family);
		if (base) await useModel(base);
	}

	async function offerFor(wanted) {
		const offered = await offerModels(api, files, wanted);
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
		const before = presets[0]?.form;
		presets = readPresets(result.data);
		basis = readBasis(result.data);
		timing = readTiming(result.data.timing);
		card = result.data.card;
		const same = presets.find(({ id }) => id === wanted);
		if (!form || moved) choosePreset(same ? wanted : RECOMMENDED, before);
		else if (same) form = refreshed(form, same, origin, before);
	}

	function choosePreset(id, before = null) {
		const found = presets.find((entry) => entry.id === id);
		if (found) form = form ? refreshed(form, found, origin, before) : presetForm(found, origin);
	}

	function choose(role, id) {
		chosen[role] = id;
		if (role === BASE_MODEL.role) lastModel.write(localStore(), datasetId, id);
	}

	async function restore() {
		const restored = restoreCheck(savedChecks.read(localStore(), datasetId), getItems());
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
		check = checked(asked, result.data, getItems());
		form = check.form;
		report = groupFindings(result.data, getItems());
		savedChecks.write(localStore(), datasetId, checkRecord(asked, result.data, check));
		if (flagged || !report.canLaunch) onFindings();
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
		const refused = refusedFindings(result.error, getItems());
		if (refused) {
			check = null;
			report = { ...refused, captionStyle: report.captionStyle };
			onFindings();
		}
	}

	return {
		load,
		choosePreset,
		chooseStart,
		runCheck,
		launch,
		choose,
		start,
		get offer() { return offer; },
		get models() { return models; },
		get chosen() { return chosen; },
		get base() { return base; },
		get needs() { return needsAt(base?.needs, options); },
		get family() { return family; },
		get starts() { return starts; },
		get startFrom() { return origin ? startFrom : ''; },
		get form() { return form; },
		set form(changed) { form = changed; },
		get promptsOfPreset() { return (presets.find(({ id }) => id === preset) ?? presets[0])?.form.sample_prompts ?? []; },
		get options() { return options; },
		get cards() { return cards; },
		get preset() { return preset; },
		get timing() { return timing; },
		get card() { return card; },
		get disk() { return stale ? null : check?.disk; },
		get findings() { return report && (report.blocking.length || flagged) ? report : null; },
		get captionStyle() { return report?.captionStyle ?? base?.captionStyle ?? PROSE; },
		get status() { return status; },
		get loadError() { return loadError; },
		get busy() { return busy; },
		get canLaunch() { return Boolean(plan && form) && !busy; },
		get launchLabel() { return ready && flagged ? 'Launch anyway' : start.later ? 'Launch later' : 'Launch'; }
	};
}
