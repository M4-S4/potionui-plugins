<script>
	import { onMount } from 'svelte';
	import DatasetWorkspace from './DatasetWorkspace.svelte';
	import Frame from './Frame.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import { getDataset, listItems } from '../lib/client.js';
	import { datasetTabs } from '../lib/tabs.js';

	let { api, datasetId, live, menu, notice, onView, ...rest } = $props();

	let dataset = $state.raw(null);
	let items = $state.raw([]);
	let loadError = $state('');

	onMount(load);

	async function load() {
		const [found, listed] = await Promise.all([getDataset(api, datasetId), listItems(api, datasetId)]);
		const refused = [found, listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		items = listed.data ?? [];
		dataset = found.data;
	}
</script>

{#if dataset}
	<DatasetWorkspace {api} bind:dataset bind:items {live} {menu} {notice} {onView} {...rest} />
{:else}
	{#snippet crumbs()}{@render menu(true)}{/snippet}
	<Frame tabs={datasetTabs([], [])} tab={rest.tab} disabled {live} {notice} {crumbs} onTab={() => {}} onOpenRun={onView}>
		<div class="flex-1 p-4">{#if loadError}<LoadFailure text={loadError} onRetry={load} />{/if}</div>
	</Frame>
{/if}
