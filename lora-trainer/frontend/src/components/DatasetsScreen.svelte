<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import DatasetForm from './DatasetForm.svelte';
	import LiveRuns from './LiveRuns.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { FIELD, FIELD_ERROR } from './field.js';
	import { deleteDataset, getLibraryItem, listDatasets, renameDataset } from '../lib/client.js';
	import { nameError, recipeLabel } from '../lib/datasetForm.js';
	import { confirm, toast } from '../lib/host.js';
	import { createThumbnails } from '../lib/media.js';
	import { datasetSummary } from '../lib/tabs.js';

	let { api, canTrain, onOpen, onOpenRun } = $props();

	let datasets = $state.raw([]);
	let loaded = $state(false);
	let loadError = $state('');
	let creating = $state(false);
	let renaming = $state(null);
	let runs = $state.raw([]);
	const rows = $derived(datasets.map((dataset) => ({ dataset, summary: datasetSummary(dataset, runs) })));

	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));

	onMount(load);

	async function load() {
		const result = await listDatasets(api);
		loaded = true;
		if (result.ok) datasets = result.data ?? [];
		loadError = result.ok ? '' : result.error.message;
	}

	function created(dataset) {
		creating = false;
		onOpen(dataset.id);
	}

	async function rename(event) {
		event.preventDefault();
		const { id, name } = renaming;
		if (nameError(name)) return;
		const result = await renameDataset(api, id, name);
		if (!result.ok) return toast(window.__potionui, 'error', result.error.message);
		datasets = datasets.map((dataset) => (dataset.id === id ? { ...dataset, ...result.data } : dataset));
		renaming = null;
	}

	async function remove(dataset) {
		const sure = await confirm(window.__potionui, {
			title: 'Delete dataset',
			message: `Delete ${dataset.name} and its captions? The images stay where they came from.`,
			variant: 'danger',
			confirmLabel: 'Delete'
		});
		if (!sure) return;
		const result = await deleteDataset(api, dataset.id);
		if (!result.ok) return toast(window.__potionui, 'error', result.error.message);
		datasets = datasets.filter((entry) => entry.id !== dataset.id);
	}
</script>

<LiveRuns {api} bind:runs onOpen={onOpenRun} />

<section class="flex flex-col gap-4">
	<div class="flex items-center justify-between gap-3">
		<h1 class="text-lg font-semibold text-fg">Datasets</h1>
		{#if canTrain && !creating}
			<ActionButton variant="primary" onclick={() => (creating = true)}>New dataset</ActionButton>
		{/if}
	</div>

	{#if creating}
		<DatasetForm {api} onCreated={created} onCancel={() => (creating = false)} />
	{/if}

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if loaded && !datasets.length}
		<div class="rounded-lg border border-dashed border-line-strong p-8 text-center text-sm text-fg-muted">
			<p class="font-medium text-fg">No dataset yet</p>
			<p>A dataset holds the images of one subject and their captions.{canTrain ? ' Create one to start.' : ''}</p>
		</div>
	{:else if datasets.length}
		<ul class="flex flex-col divide-y divide-line rounded-lg border border-line bg-surface-1">
			{#each rows as { dataset, summary } (dataset.id)}
				<li class="flex flex-wrap items-center gap-3 px-4 py-3">
					{#if renaming?.id === dataset.id}
						<form class="flex flex-1 flex-wrap items-center gap-2" onsubmit={rename}>
							<input class="{FIELD} max-w-xs" aria-label="New name" bind:value={renaming.name} />
							<ActionButton variant="primary" type="submit" disabled={Boolean(nameError(renaming.name))}>Save</ActionButton>
							<ActionButton onclick={() => (renaming = null)}>Cancel</ActionButton>
							{#if nameError(renaming.name)}<span class={FIELD_ERROR}>{nameError(renaming.name)}</span>{/if}
						</form>
					{:else}
						<button type="button" class="flex min-w-0 flex-1 items-center gap-3 text-left" onclick={() => onOpen(dataset.id)}>
							<Thumbnail {thumbnails} source={dataset.cover} label="" size="h-14 w-14" />
							<span class="flex min-w-0 flex-col">
								<span class="truncate font-medium text-fg hover:text-accent">{dataset.name}</span>
								<span class="text-xs text-fg-muted">{recipeLabel(dataset.recipe)} · {dataset.trigger_word} {dataset.class_word}</span>
								<span class="text-xs text-fg-muted">{summary.text}{#if summary.waiting}{' · '}<span class="text-warning">{summary.waiting}</span>{/if}</span>
							</span>
						</button>
						<ActionButton onclick={() => (renaming = { id: dataset.id, name: dataset.name })}>Rename</ActionButton>
						<ActionButton variant="danger" onclick={() => remove(dataset)}>Delete</ActionButton>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</section>
