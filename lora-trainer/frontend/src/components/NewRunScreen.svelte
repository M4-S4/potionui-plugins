<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import FindingList from './FindingList.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import RunOptions from './RunOptions.svelte';
	import { FIELD, LABEL } from './field.js';
	import { createRun, findBaseModels, getDataset, listItems, listModels, runPreflight } from '../lib/client.js';
	import { checked, isStale, launchBody, launchReady, optionsOf, readBaseModels, refusedFindings } from '../lib/newRun.js';
	import { MODEL_ROLES, groupFindings, modelChoices, planOf } from '../lib/preflight.js';

	let { api, admin, datasetId, onBack, onLaunched } = $props();

	const [BASE] = MODEL_ROLES;

	let dataset = $state.raw(null);
	let items = $state.raw([]);
	let choices = $state.raw({});
	let optionChoices = $state.raw(readBaseModels([], null).choices);
	let chosen = $state(Object.fromEntries(MODEL_ROLES.map(({ role }) => [role, ''])));
	let form = $state(null);
	let check = $state.raw(null);
	let report = $state.raw(null);
	let refusal = $state('');
	let loadError = $state('');
	let busy = $state(false);

	const plan = $derived(planOf(chosen));
	const preset = $derived(choices[BASE.role]?.find((model) => model.id === chosen[BASE.role])?.preset ?? '');
	const stale = $derived(isStale(check, plan, form));
	const ready = $derived(launchReady(check, plan, form));

	onMount(load);

	async function load() {
		const [found, listed, ...lists] = await Promise.all([
			getDataset(api, datasetId),
			listItems(api, datasetId),
			...MODEL_ROLES.map(({ type }) => listModels(api, type, admin))
		]);
		const refused = [found, listed, ...lists].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		dataset = found.data;
		items = listed.data ?? [];
		const listedChoices = lists.map((result) => modelChoices(result.data));
		const offered = await findBaseModels(api, listedChoices[0].map((choice) => choice.id));
		if (!offered.ok) refusal = offered.error.message;
		const base = readBaseModels(listedChoices[0], offered.ok ? offered.data : null);
		optionChoices = base.choices;
		choices = Object.fromEntries(MODEL_ROLES.map(({ role }, index) => [role, index ? listedChoices[index] : base.models]));
	}

	async function runCheck() {
		const asked = plan;
		busy = true;
		refusal = '';
		const result = await runPreflight(api, datasetId, { ...asked, options: optionsOf(form) });
		busy = false;
		if (!result.ok) {
			check = null;
			report = null;
			refusal = result.error.message;
			return;
		}
		check = checked(asked, result.data);
		form = check.form;
		report = groupFindings(result.data, items);
	}

	async function launch() {
		busy = true;
		refusal = '';
		const result = await createRun(api, launchBody(datasetId, check));
		busy = false;
		if (result.ok) return onLaunched(result.data.id);
		refusal = result.error.message;
		const findings = refusedFindings(result.error, items);
		if (findings) {
			check = null;
			report = findings;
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
					<label class={LABEL}>
						{label}
						<select class={FIELD} bind:value={chosen[role]}>
							<option value="">Choose a model</option>
							{#each choices[role] ?? [] as choice (choice.id)}
								<option value={choice.id} disabled={Boolean(choice.reason)}>{choice.reason ? `${choice.label} (${choice.reason})` : choice.label}</option>
							{/each}
						</select>
						{#if choices[role]?.length === 0}<span class="text-xs text-fg-subtle">{empty}</span>{/if}
					</label>
				{/each}
			</div>
			{#if preset}
				<p class="text-sm text-fg-muted">Proposed hardware profile: <span class="font-mono text-fg">{preset}</span></p>
			{/if}
		</section>

		{#if form}
			<details class="rounded-lg border border-line bg-surface-1 p-4">
				<summary class="cursor-pointer text-md font-semibold text-fg">Advanced options</summary>
				<div class="pt-3">
					<RunOptions bind:form choices={optionChoices} />
				</div>
			</details>
		{/if}

		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<div class="flex flex-wrap items-center gap-2">
				<h2 class="mr-auto text-md font-semibold text-fg">Check and launch</h2>
				<ActionButton disabled={busy || !plan} onclick={runCheck}>{busy ? 'Working…' : 'Check'}</ActionButton>
				<ActionButton variant="primary" disabled={busy || !ready} onclick={launch}>Launch</ActionButton>
			</div>
			{#if stale}
				<Notice tone="warning" text="A model or an option changed since the last check. Check again before launching." />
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
				<FindingList title="Blocking" tone="danger" group={report.blocking} />
				<FindingList title="Warnings" tone="warning" group={report.warnings} />
			{/if}
		</section>
	{/if}
</section>
