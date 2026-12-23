<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import CaptionPanel from './CaptionPanel.svelte';
	import EmptyState from './EmptyState.svelte';
	import ImageAdder from './ImageAdder.svelte';
	import ItemCard from './ItemCard.svelte';
	import { fail } from '../lib/browser.js';
	import { POLL_MS, isRunning, nextJob, readJob, readWriter } from '../lib/captions.js';
	import { cancelCaptions, getCaptionJob, getCaptionWriter, getLibraryItem, listItems, startCaptions } from '../lib/client.js';
	import { createItemEditor } from '../lib/itemEditor.js';
	import { ACTIVE, EXCLUDED, PROSE, idsToSwitch, itemCounts, keepSelected, toggleSelected, withAdded } from '../lib/items.js';
	import { createThumbnails } from '../lib/media.js';
	import { readyToTrain } from '../lib/tabs.js';

	let { api, datasetId, items = $bindable(), onTrain } = $props();

	let selected = $state.raw([]);
	let job = $state.raw(readJob(null));
	let writer = $state.raw(readWriter(null));
	let captionBusy = $state(false);
	let showTemplate = $state(true);
	let style = $state(PROSE);
	let timer = null;
	let closed = false;

	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const editor = createItemEditor({ api: () => api, read: () => items, write: (changed) => (items = changed), style: () => style });
	const counts = $derived(itemCounts(items, style));
	const trainable = $derived(readyToTrain(items, style));

	onMount(load);

	async function load() {
		const [current, state] = await Promise.all([getCaptionJob(api, datasetId), getCaptionWriter(api)]);
		writer = readWriter(state.ok ? state.data : null);
		if (current.ok) follow(current.data);
	}

	onDestroy(() => {
		closed = true;
		clearTimeout(timer);
	});

	function follow(data) {
		const wasRunning = isRunning(job);
		clearTimeout(timer);
		job = nextJob(job, data);
		if (isRunning(job)) timer = setTimeout(poll, POLL_MS);
		else if (wasRunning) reloadItems();
	}

	async function poll() {
		const result = await getCaptionJob(api, datasetId);
		if (closed) return;
		if (result.ok) follow(result.data);
		else fail(result.error);
	}

	async function reloadItems() {
		const result = await listItems(api, datasetId);
		if (!result.ok) return fail(result.error);
		items = result.data ?? [];
		selected = keepSelected(selected, items);
	}

	async function captionJob(call) {
		captionBusy = true;
		const result = await call(api, datasetId, style);
		captionBusy = false;
		if (result.ok) follow(result.data);
		else fail(result.error);
	}

	async function setSelectedState(state) {
		for (const id of idsToSwitch(items, selected, state)) {
			if (!(await editor.setState(id, state))) return;
		}
	}

	async function remove(ids) {
		await editor.remove(ids, `Remove ${ids.length === 1 ? 'this image' : `these ${ids.length} images`} from the dataset? The images stay where they came from.`);
		selected = keepSelected(selected, items);
	}
</script>

<section class="flex flex-col gap-4">
	<ImageAdder {api} {datasetId} {counts} {trainable} onAdded={(added) => (items = withAdded(items, added))} {onTrain} />

	<CaptionPanel
		{job}
		{writer}
		uncaptioned={counts.uncaptioned}
		template={job.template}
		bind:showTemplate
		bind:style
		busy={captionBusy}
		onStart={() => captionJob(startCaptions)}
		onCancel={() => captionJob(cancelCaptions)}
	/>

	{#if selected.length}
		<div class="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm">
			<span class="mr-auto text-fg">{selected.length} selected</span>
			<ActionButton onclick={() => setSelectedState(ACTIVE)}>Include</ActionButton>
			<ActionButton onclick={() => setSelectedState(EXCLUDED)}>Exclude</ActionButton>
			<ActionButton variant="danger" onclick={() => remove(selected)}>Remove</ActionButton>
			<ActionButton onclick={() => (selected = [])}>Clear selection</ActionButton>
		</div>
	{/if}

	{#if items.length}
		<ul class="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
			{#each items as item, index (item.id)}
				<ItemCard
					{item}
					position={index + 1}
					{thumbnails}
					template={job.template}
					{showTemplate}
					{style}
					selected={selected.includes(item.id)}
					onSelect={() => (selected = toggleSelected(selected, item.id))}
					onCaption={editor.caption}
					onVariants={editor.vary}
					onSwitch={editor.switchState}
					onRemove={() => remove([item.id])}
				/>
			{/each}
		</ul>
	{:else}
		<EmptyState title="No image yet" text="Add images of the subject from your Library, your History or your Kits, or upload them from this computer." />
	{/if}
</section>
