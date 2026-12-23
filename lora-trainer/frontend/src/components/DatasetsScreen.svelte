<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import DatasetForm from './DatasetForm.svelte';
	import FinishedTrainings from './FinishedTrainings.svelte';
	import LiveRuns from './LiveRuns.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import RunsList from './RunsList.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { FIELD, FIELD_ERROR } from './field.js';
	import { deleteDataset, getLibraryItem, getRunEvents, listDatasets, listRuns, renameDataset } from '../lib/client.js';
	import { nameError, recipeLabel } from '../lib/datasetForm.js';
	import { emptyFeed, readEvents } from '../lib/events.js';
	import { confirm, toast } from '../lib/host.js';
	import { createThumbnails } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import { RUN_POLL_MS, isEngaged, isLive } from '../lib/runs.js';

	let { api, canTrain, onOpen, onOpenRun } = $props();

	let datasets = $state.raw([]);
	let loaded = $state(false);
	let loadError = $state('');
	let creating = $state(false);
	let renaming = $state(null);
	let runs = $state.raw([]);
	let runsLoaded = $state(false);
	let runsError = $state('');
	let feeds = $state.raw({});
	const poller = createPoller(followRuns, { set: (callback, delay) => setTimeout(callback, delay), clear: (id) => clearTimeout(id) }, RUN_POLL_MS);
	const live = $derived(runs.filter(isLive));
	const past = $derived(runs.filter((run) => !isLive(run)));

	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));

	onMount(() => {
		load();
		poller.poll();
	});

	onDestroy(poller.close);

	async function followRuns() {
		const result = await listRuns(api);
		if (poller.closed()) return false;
		runsLoaded = true;
		runsError = result.ok ? '' : result.error.message;
		if (!result.ok) return live.length > 0;
		const engaged = (result.data ?? []).filter(isEngaged);
		const read = await Promise.all(engaged.map(({ id }) => readEvents((offset) => getRunEvents(api, id, offset), feeds[id] ?? emptyFeed())));
		if (poller.closed()) return false;
		feeds = Object.fromEntries(engaged.map(({ id }, index) => [id, read[index].feed]));
		runs = result.data ?? [];
		return live.length > 0;
	}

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
		datasets = datasets.map((dataset) => (dataset.id === id ? result.data : dataset));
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

<LiveRuns runs={live} {feeds} onOpen={onOpenRun} />

<FinishedTrainings {api} {thumbnails} onOpen={onOpenRun} />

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
			{#each datasets as dataset (dataset.id)}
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
							</span>
						</button>
						<ActionButton onclick={() => (renaming = { id: dataset.id, name: dataset.name })}>Rename</ActionButton>
						<ActionButton variant="danger" onclick={() => remove(dataset)}>Delete</ActionButton>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	{#if past.length || !live.length}
		<RunsList runs={past} loaded={runsLoaded} loadError={runsError} onRetry={poller.poll} onOpen={onOpenRun} />
	{/if}
</section>
