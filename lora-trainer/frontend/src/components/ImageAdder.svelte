<script>
	import { onDestroy } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import { fail, pickImages, tell } from '../lib/browser.js';
	import { addItems, uploadToLibrary } from '../lib/client.js';
	import { addedNotes, refsOf } from '../lib/media.js';
	import { IMAGE_FILES, failedNotes, uploadFiles, uploadLabel } from '../lib/upload.js';

	let { api, datasetId, counts, trainable, onAdded, onTrain } = $props();

	let upload = $state.raw(null);
	let fileInput = $state(null);
	let uploading = null;
	let closed = false;

	onDestroy(() => {
		closed = true;
		uploading?.abort();
	});

	function pick() {
		const opened = pickImages({ title: 'Add images to the dataset', onConfirm: (keys, picked) => addPicked(picked) });
		if (!opened) tell('warning', 'The media picker of the app is not available');
	}

	function addPicked(picked) {
		const { refs, left } = refsOf(picked);
		return add(refs, left);
	}

	async function add(refs, left) {
		let skipped = 0;
		if (refs.length) {
			const result = await addItems(api, datasetId, refs);
			if (!result.ok) return fail(result.error);
			onAdded(result.data.added);
			skipped = result.data.skipped.length;
		}
		for (const note of addedNotes(left, skipped)) tell('warning', note);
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
		for (const note of failedNotes(sent.failed)) tell('error', note);
		await add(sent.refs, 0);
	}
</script>

<div class="flex flex-wrap items-center gap-3">
	<p class="mr-auto text-sm text-fg-muted">{counts.active} active, {counts.excluded} excluded</p>
	<ActionButton variant={trainable ? 'secondary' : 'primary'} onclick={pick}>Add images</ActionButton>
	<ActionButton disabled={upload !== null} onclick={() => fileInput?.click()}>Upload from this computer</ActionButton>
	<input hidden type="file" accept={IMAGE_FILES} multiple bind:this={fileInput} onchange={uploadChosen} />
	{#if trainable}<ActionButton variant="primary" onclick={onTrain}>Go to Training</ActionButton>{/if}
</div>

{#if upload}
	<div class="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm" role="status">
		<span class="mr-auto text-fg">{uploadLabel(upload)}</span>
		<ActionButton variant="danger" onclick={() => uploading?.abort()}>Cancel upload</ActionButton>
	</div>
{/if}
