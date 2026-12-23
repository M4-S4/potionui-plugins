<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import CaptionPanel from './CaptionPanel.svelte';
	import ItemCard from './ItemCard.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import WorkflowSteps from './WorkflowSteps.svelte';
	import { POLL_MS, isRunning, nextJob, readJob, readWriter } from '../lib/captions.js';
	import {
		addItems,
		cancelCaptions,
		getCaptionJob,
		getCaptionWriter,
		getDataset,
		getLibraryItem,
		listItems,
		removeItem,
		setCaption,
		setItemState,
		setVariants,
		startCaptions,
		uploadToLibrary
	} from '../lib/client.js';
	import { recipeLabel } from '../lib/datasetForm.js';
	import { confirm, openImagePicker, toast } from '../lib/host.js';
	import { ACTIVE, EXCLUDED, PROSE, idsToSwitch, itemCounts, keepSelected, replaceItem, switchedState, toggleSelected, withAdded, withoutItems } from '../lib/items.js';
	import { addedNotes, createThumbnails, refsOf } from '../lib/media.js';
	import { TRAINING, datasetSteps } from '../lib/workflow.js';
	import { IMAGE_FILES, failedNotes, uploadFiles, uploadLabel } from '../lib/upload.js';

	let { api, datasetId, onBack, onTrain } = $props();

	let dataset = $state.raw(null);
	let items = $state.raw([]);
	let selected = $state.raw([]);
	let job = $state.raw(readJob(null));
	let writer = $state.raw(readWriter(null));
	let loadError = $state('');
	let captionBusy = $state(false);
	let showTemplate = $state(true);
	let style = $state(PROSE);
	let upload = $state.raw(null);
	let fileInput = $state(null);
	let uploading = null;
	let timer = null;
	let closed = false;

	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const counts = $derived(itemCounts(items, style));
	const steps = $derived(datasetSteps(items, style));
	const trainable = $derived(steps.some((step) => step.id === TRAINING && step.current));
	const host = () => window.__potionui;
	const fail = (error) => toast(host(), 'error', error.message);

	onMount(load);

	async function load() {
		const [found, listed, current, state] = await Promise.all([
			getDataset(api, datasetId),
			listItems(api, datasetId),
			getCaptionJob(api, datasetId),
			getCaptionWriter(api)
		]);
		const refused = [found, listed].find((result) => !result.ok);
		loadError = refused?.error.message ?? '';
		if (refused) return;
		dataset = found.data;
		items = listed.data ?? [];
		writer = readWriter(state.ok ? state.data : null);
		if (current.ok) follow(current.data);
	}

	onDestroy(() => {
		closed = true;
		clearTimeout(timer);
		uploading?.abort();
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

	function addImages() {
		const opened = openImagePicker(host(), document, { title: 'Add images to the dataset', onConfirm: (keys, picked) => add(picked) });
		if (!opened) toast(host(), 'warning', 'The media picker of the app is not available');
	}

	function add(picked) {
		const { refs, left } = refsOf(picked);
		return addRefs(refs, left);
	}

	async function addRefs(refs, left) {
		let skipped = 0;
		if (refs.length) {
			const result = await addItems(api, datasetId, refs);
			if (!result.ok) return fail(result.error);
			items = withAdded(items, result.data.added);
			skipped = result.data.skipped.length;
		}
		for (const note of addedNotes(left, skipped)) toast(host(), 'warning', note);
	}

	async function uploadChosen(event) {
		const files = [...event.currentTarget.files];
		event.currentTarget.value = '';
		if (!files.length) return;
		uploading = new AbortController();
		const send = (file, onPercent, signal) => uploadToLibrary(api, file, onPercent, signal);
		const sent = await uploadFiles(send, files, { signal: uploading.signal, onProgress: (step) => (upload = step) });
		uploading = null;
		upload = null;
		if (closed) return;
		for (const note of failedNotes(sent.failed)) toast(host(), 'error', note);
		await addRefs(sent.refs, 0);
	}

	async function changed(request) {
		const result = await request;
		if (result.ok) items = replaceItem(items, result.data);
		else fail(result.error);
		return result.ok;
	}

	function caption(item, text) {
		return changed(setCaption(api, item.id, text, style));
	}

	function vary(item, texts) {
		return changed(setVariants(api, item.id, texts));
	}

	function switchState(item) {
		return changed(setItemState(api, item.id, switchedState(item)));
	}

	async function setSelectedState(state) {
		for (const id of idsToSwitch(items, selected, state)) {
			if (!(await changed(setItemState(api, id, state)))) return;
		}
	}

	async function remove(ids) {
		const sure = await confirm(host(), {
			title: 'Remove images',
			message: `Remove ${ids.length === 1 ? 'this image' : `these ${ids.length} images`} from the dataset? The images stay where they came from.`,
			variant: 'danger',
			confirmLabel: 'Remove'
		});
		if (!sure) return;
		const removed = [];
		for (const id of ids) {
			const result = await removeItem(api, id);
			if (!result.ok) {
				fail(result.error);
				break;
			}
			removed.push(id);
		}
		items = withoutItems(items, removed);
		selected = keepSelected(selected, items);
	}
</script>

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>All datasets</ActionButton>
		{#if dataset}
			<div class="flex min-w-0 flex-1 flex-col">
				<h1 class="truncate text-lg font-semibold text-fg">{dataset.name}</h1>
				<p class="text-xs text-fg-muted">
					{recipeLabel(dataset.recipe)} · {dataset.trigger_word} {dataset.class_word} · {counts.total} images, {counts.active} active, {counts.excluded} excluded
				</p>
			</div>
			<ActionButton variant={trainable ? 'secondary' : 'primary'} onclick={addImages}>Add images</ActionButton>
			<ActionButton disabled={upload !== null} onclick={() => fileInput?.click()}>Upload from this computer</ActionButton>
			<input hidden type="file" accept={IMAGE_FILES} multiple bind:this={fileInput} onchange={uploadChosen} />
			<ActionButton variant={trainable ? 'primary' : 'secondary'} onclick={onTrain}>Train a LoRA with this dataset</ActionButton>
		{/if}
	</div>

	{#if dataset}<WorkflowSteps {steps} />{/if}

	{#if upload}
		<div class="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm" role="status">
			<span class="mr-auto text-fg">{uploadLabel(upload)}</span>
			<ActionButton variant="danger" onclick={() => uploading?.abort()}>Cancel upload</ActionButton>
		</div>
	{/if}

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if dataset}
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
						onCaption={caption}
						onVariants={vary}
						onSwitch={switchState}
						onRemove={() => remove([item.id])}
					/>
				{/each}
			</ul>
		{:else}
			<div class="rounded-lg border border-dashed border-line-strong p-8 text-center text-sm text-fg-muted">
				<p class="font-medium text-fg">No image yet</p>
				<p>Add images of the subject from your Library, your History or your Kits, or upload them from this computer.</p>
			</div>
		{/if}
	{/if}
</section>
