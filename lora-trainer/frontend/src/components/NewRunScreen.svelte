<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import FindingImage from './FindingImage.svelte';
	import FindingList from './FindingList.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import RunOptions from './RunOptions.svelte';
	import { FIELD, LABEL } from './field.js';
	import { createRun, findBaseModels, getDataset, getLibraryItem, listItems, listModels, listSources, removeItem, runPreflight, setCaption, setItemState, setVariants } from '../lib/client.js';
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
		needLines,
		optionsOf,
		preselected,
		readBaseModels,
		refusedFindings,
		restoreCheck,
		sampleSeconds,
		savedChecks,
		startOf,
		trainingChoices
	} from '../lib/newRun.js';
	import { isPreserving, withPreservation } from '../lib/preservation.js';
	import { SHAPE_OPTIONS, startGroups, startOrigin, withOrigin } from '../lib/startFrom.js';
	import { MODEL_ROLES, groupFindings, modelChoices, planOf } from '../lib/preflight.js';

	let { api, admin, datasetId, onBack, onLaunched } = $props();

	const [BASE, ...COMPANION_ROLES] = MODEL_ROLES;
	const NEED_TONES = { muted: 'text-fg-muted', warning: 'text-warning' };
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
	let wanted = $state.raw({});
	let check = $state.raw(null);
	let report = $state.raw(null);
	let refusal = $state('');
	let loadError = $state('');
	let busy = $state(false);
	let kept = $state(false);
	let start = $state({ later: false, at: '', idleMinutes: 30 });

	const base = $derived(choices[BASE.role]?.find((model) => model.id === chosen[BASE.role]) ?? null);
	const startChoices = $derived(startGroups(sources, chosen[BASE.role], (date) => date.toLocaleString()));
	const origin = $derived(startOrigin(sources, chosen[BASE.role], startFrom));
	const plan = $derived(withOrigin(planOf(chosen, base?.family ?? family), origin));
	const shownFamily = $derived(familyLabel(families, base?.family ?? family));
	const quality = $derived(optionChoices.sample_quality.find((offered) => offered.value === form?.sample_quality) ?? null);
	const needs = $derived(needLines(base?.needs, freeVramMib, form?.max_steps, sampleSeconds(form, quality?.measure), form ?? wanted));
	const trainings = $derived(dataset ? trainingChoices(base?.needs, form ?? wanted, dataset) : []);
	const stale = $derived(isStale(check, plan, form, items));
	const ready = $derived(launchReady(check, plan, form, items));

	onMount(load);

	$effect(() => {
		const wanted = base?.family;
		if (wanted && family && wanted !== family) switchFamily(wanted);
	});

	async function load() {
		const [found, itemList, startable, ...listed] = await Promise.all([
			getDataset(api, datasetId),
			listItems(api, datasetId),
			listSources(api),
			...MODEL_ROLES.map(({ type }) => listModels(api, type, admin))
		]);
		const refused = [found, itemList, startable, ...listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		dataset = found.data;
		items = itemList.data ?? [];
		sources = startable.data ?? [];
		lists = listed.map((result) => modelChoices(result.data));
		await offer(null);
		for (const { role } of COMPANION_ROLES) {
			if (!chosen[role]) chosen[role] = preselected(choices[role]);
		}
		await restore();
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

	async function switchFamily(wanted) {
		await offer(wanted);
		for (const { role } of COMPANION_ROLES) chosen[role] = preselected(choices[role]);
		wanted = withPreservation({}, isPreserving(form ?? wanted));
		form = null;
		check = null;
		report = null;
	}

	async function restore() {
		const restored = restoreCheck(savedChecks.read(storage(), datasetId), items);
		if (restored?.family && restored.family !== family) await offer(restored.family);
		if (!restored || !MODEL_ROLES.every(({ role }) => choices[role]?.some((choice) => choice.id === restored.chosen[role]))) return;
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

	function train(on) {
		if (form) form = withPreservation(form, on);
		else wanted = withPreservation({}, on);
	}

	function chooseStart(id) {
		startFrom = id;
		if (form && origin) form = fitToSteps({ ...form, ...origin.options }).form;
	}

	async function runCheck() {
		const asked = plan;
		busy = true;
		kept = false;
		refusal = '';
		const result = await runPreflight(api, datasetId, { ...asked, options: form ? optionsOf(form) : wanted });
		busy = false;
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
	}

	async function launch() {
		busy = true;
		refusal = '';
		const result = await createRun(api, launchBody(datasetId, check, startOf(start)));
		busy = false;
		if (result.ok) {
			savedChecks.forget(storage(), datasetId);
			return onLaunched(result.data.id);
		}
		refusal = result.error.message;
		const findings = refusedFindings(result.error, items);
		if (findings) {
			check = null;
			report = { ...findings, captionStyle: report.captionStyle };
		}
	}
</script>

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>Back to the dataset</ActionButton>
		<h1 class="min-w-0 flex-1 truncate text-lg font-semibold text-fg">New run{dataset ? ` with ${dataset.name}` : ''}</h1>
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if dataset}
		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<h2 class="text-md font-semibold text-fg">Models</h2>
			<div class="grid gap-3 sm:grid-cols-3">
				{#each MODEL_ROLES as { role, label, empty } (role)}
					{@const note = role === BASE.role || !companions[role] ? '' : companionNote(chosen[role], choices[role] ?? [], companions[role])}
					<label class={LABEL}>
						{label}
						<select class={FIELD} bind:value={chosen[role]}>
							<option value="">Choose a model</option>
							{#each choices[role] ?? [] as choice (choice.id)}
								<option value={choice.id} disabled={Boolean(choice.reason)}>{choiceLabel(choice)}</option>
							{/each}
						</select>
						{#if choices[role]?.length === 0}<span class="text-xs text-fg-subtle">{empty}</span>{/if}
						{#if note}<span class="text-xs text-warning">{note}</span>{/if}
					</label>
				{/each}
			</div>
			{#if startChoices.length}
				<label class="{LABEL} sm:max-w-md">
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
			{#if shownFamily}
				<p class="text-sm text-fg-muted">Model family: <span class="text-fg">{shownFamily}</span></p>
			{/if}
			{#if base?.preset}
				<div class="flex flex-col gap-1 rounded-md bg-surface-2 p-3">
					<h3 class="text-sm font-semibold text-fg">What this run needs</h3>
					<p class="text-sm text-fg-muted">Hardware profile: <span class="font-mono text-fg">{base.preset}</span></p>
					{#each needs as line, index (index)}
						<p class="text-sm {NEED_TONES[line.tone]}">{line.text}</p>
					{/each}
				</div>
			{/if}
		</section>

		<fieldset class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<legend class="sr-only">Training</legend>
			<h2 class="text-md font-semibold text-fg">Training</h2>
			<div class="grid gap-3 sm:grid-cols-2">
				{#each trainings as option (option.on)}
					<label class="flex items-start gap-2 rounded-md border p-3 text-sm text-fg {option.chosen ? 'border-accent bg-surface-2' : 'border-line'}">
						<input class="mt-1" type="radio" name="lt-training" checked={option.chosen} onchange={() => train(option.on)} />
						<span class="flex min-w-0 flex-col gap-0.5">
							<span class="font-semibold">{option.label}</span>
							{#if option.time}<span>{option.time}</span>{/if}
							<span class="text-xs text-fg-muted">{option.note}</span>
						</span>
					</label>
				{/each}
			</div>
		</fieldset>

		{#if form}
			<details class="rounded-lg border border-line bg-surface-1 p-4">
				<summary class="cursor-pointer text-md font-semibold text-fg">Advanced options</summary>
				<div class="pt-3">
					<RunOptions bind:form choices={optionChoices} fixed={origin ? SHAPE_OPTIONS : []} />
				</div>
			</details>
		{/if}

		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<div class="flex flex-wrap items-center gap-2">
				<h2 class="mr-auto text-md font-semibold text-fg">Check and launch</h2>
				<ActionButton disabled={busy || !plan} onclick={runCheck}>{busy ? 'Working…' : 'Check'}</ActionButton>
				<ActionButton variant="primary" disabled={busy || !ready} onclick={launch}>{start.later ? 'Launch later' : 'Launch'}</ActionButton>
			</div>
			<fieldset class="flex flex-wrap items-end gap-3">
				<label class="flex items-center gap-2 text-sm text-fg-muted">
					<input type="checkbox" bind:checked={start.later} />
					Start later
				</label>
				{#if start.later}
					<label class={LABEL}>
						Not before
						<input class={FIELD} type="datetime-local" bind:value={start.at} />
					</label>
					<label class={LABEL}>
						Once the graphics card has been free for (minutes)
						<input class={FIELD} type="number" min="0" max="1440" step="1" bind:value={start.idleMinutes} />
					</label>
				{/if}
			</fieldset>
			{#if kept && !stale}
				<p class="text-sm text-fg-muted">Result of your last check: the dataset, the models and the options have not changed since.</p>
			{/if}
			{#if stale}
				<Notice tone="warning" text="A model, an option or an image changed since the last check. Check again before launching." />
			{/if}
			{#if refusal}
				<Notice tone="danger" text={refusal} />
			{/if}
			{#if check?.disk}
				<p class="text-sm text-fg-muted">Disk space: this run needs about {check.disk.needed}, {check.disk.free} are free.</p>
			{/if}
			{#if report}
				{#if report.canLaunch && !stale}
					<Notice tone="success" text="Nothing blocks a run with this dataset, these models and these options." />
				{/if}
				<FindingList title="Blocking" tone="danger" messages={report.blocking} />
				<FindingList title="Warnings" tone="warning" messages={report.warnings} />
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
			{/if}
		</section>
	{/if}
</section>
