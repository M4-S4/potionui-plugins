<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import FindingList from './FindingList.svelte';
	import Notice from './Notice.svelte';
	import { FIELD, LABEL } from './field.js';
	import { listModels, runPreflight } from '../lib/client.js';
	import { MODEL_ROLES, groupFindings, modelChoices, planOf } from '../lib/preflight.js';

	let { api, datasetId, items } = $props();

	let choices = $state.raw({});
	let chosen = $state(Object.fromEntries(MODEL_ROLES.map(({ role }) => [role, ''])));
	let busy = $state(false);
	let refusal = $state('');
	let report = $state.raw(null);

	const plan = $derived(planOf(chosen));

	onMount(async () => {
		const lists = await Promise.all(MODEL_ROLES.map(({ type }) => listModels(api, type)));
		choices = Object.fromEntries(MODEL_ROLES.map(({ role }, index) => [role, lists[index].ok ? modelChoices(lists[index].data) : []]));
	});

	async function check() {
		busy = true;
		refusal = '';
		const result = await runPreflight(api, datasetId, plan);
		busy = false;
		if (result.ok) report = groupFindings(result.data, items);
		else {
			report = null;
			refusal = result.error.message;
		}
	}
</script>

<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
	<div class="flex flex-wrap items-center gap-2">
		<h2 class="mr-auto text-md font-semibold text-fg">Check before training</h2>
		<ActionButton variant="primary" disabled={busy || !plan} onclick={check}>{busy ? 'Checking…' : 'Check the dataset'}</ActionButton>
	</div>
	<div class="grid gap-3 sm:grid-cols-3">
		{#each MODEL_ROLES as { role, label } (role)}
			<label class={LABEL}>
				{label}
				<select class={FIELD} bind:value={chosen[role]}>
					<option value="">Choose a model</option>
					{#each choices[role] ?? [] as choice (choice.id)}
						<option value={choice.id}>{choice.label}</option>
					{/each}
				</select>
			</label>
		{/each}
	</div>
	{#if refusal}
		<Notice tone="danger" text={refusal} />
	{:else if report}
		{#if report.canLaunch}
			<Notice tone="success" text="Nothing blocks a run with this dataset and these models." />
		{/if}
		<FindingList title="Blocking" tone="danger" group={report.blocking} />
		<FindingList title="Warnings" tone="warning" group={report.warnings} />
	{/if}
</section>
