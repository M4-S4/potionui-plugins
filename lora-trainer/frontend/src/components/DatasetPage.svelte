<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import DatasetResults from './DatasetResults.svelte';
	import DatasetScreen from './DatasetScreen.svelte';
	import LiveRuns from './LiveRuns.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import NewRunScreen from './NewRunScreen.svelte';
	import Tabs from './Tabs.svelte';
	import { getDataset, listItems } from '../lib/client.js';
	import { recipeLabel } from '../lib/datasetForm.js';
	import { datasetTabs, runsOf } from '../lib/tabs.js';
	import { DATASET, NEW_RUN, RESULTS } from '../lib/view.js';

	let { api, admin, datasetId, tab, onTab, onBack, onLaunched, onOpenRun } = $props();

	let dataset = $state.raw(null);
	let items = $state.raw([]);
	let runs = $state.raw([]);
	let loadError = $state('');
	let trainingOpened = $state(false);

	const own = $derived(runsOf(runs, datasetId));
	const tabs = $derived(datasetTabs(items, own));

	onMount(load);

	$effect(() => {
		if (tab === NEW_RUN) trainingOpened = true;
	});

	async function load() {
		const [found, listed] = await Promise.all([getDataset(api, datasetId), listItems(api, datasetId)]);
		const refused = [found, listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		items = listed.data ?? [];
		dataset = found.data;
	}
</script>

{#snippet panel(id, content)}
	<div role="tabpanel" id="panel-{id}" aria-labelledby="tab-{id}" hidden={tab !== id}>{@render content()}</div>
{/snippet}

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>All datasets</ActionButton>
		{#if dataset}
			<div class="flex min-w-0 flex-1 flex-col">
				<h1 class="truncate text-lg font-semibold text-fg">{dataset.name}</h1>
				<p class="text-xs text-fg-muted">{recipeLabel(dataset.recipe)} · {dataset.trigger_word} {dataset.class_word}</p>
			</div>
		{/if}
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if dataset}
		<LiveRuns {api} {datasetId} bind:runs onOpen={onOpenRun} />
		<Tabs {tabs} current={tab} label="Parts of the dataset" onChoose={onTab} />

		{#snippet images()}
			<DatasetScreen {api} {datasetId} bind:items onTrain={() => onTab(NEW_RUN)} />
		{/snippet}
		{#snippet training()}
			{#if trainingOpened}<NewRunScreen {api} {admin} {dataset} bind:items active={tab === NEW_RUN} {onLaunched} />{/if}
		{/snippet}
		{#snippet results()}
			{#if tab === RESULTS}
				<div class="flex flex-col gap-4"><DatasetResults {api} {datasetId} runs={own} onOpen={onOpenRun} /></div>
			{/if}
		{/snippet}
		{@render panel(DATASET, images)}
		{@render panel(NEW_RUN, training)}
		{@render panel(RESULTS, results)}
	{/if}
</section>
