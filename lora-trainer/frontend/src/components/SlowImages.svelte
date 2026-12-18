<script>
	import ActionButton from './ActionButton.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { getLibraryItem, getLosses } from '../lib/client.js';
	import { MIN_SAMPLES, SLOW_RATIO, hardestBand, ratioLabel, readLosses, slowImages } from '../lib/losses.js';
	import { createThumbnails } from '../lib/media.js';

	let { api, runId, step, onOpenDataset } = $props();

	let losses = $state.raw(readLosses(null));
	let error = $state('');
	let loading = false;

	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const slow = $derived(slowImages(losses));

	$effect(() => {
		step;
		load();
	});

	async function load() {
		if (loading) return;
		loading = true;
		const found = await getLosses(api, runId);
		loading = false;
		if (found.ok) losses = readLosses(found.data);
		error = found.ok ? '' : found.error.message;
	}
</script>

{#if losses.samples || error}
	<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
		<h2 class="text-md font-semibold text-fg">Images that learn slowly</h2>
		<p class="text-xs text-fg-muted">
			Images whose loss stays at {SLOW_RATIO} times the dataset average or more at the same noise level, over {MIN_SAMPLES} steps or more.
			Look at them in the dataset: a blurry image, an odd crop or a caption that tells something else.
		</p>
		{#if error}
			<p class="text-sm text-danger">{error}</p>
		{:else if slow.length}
			<ul class="flex flex-col gap-2">
				{#each slow as image (image.file)}
					<li class="flex items-center gap-3">
						{#if image.mediaRef}
							<Thumbnail {thumbnails} source={image.mediaRef} label={image.file} size="h-14 w-14" />
						{:else}
							<div class="flex h-14 w-14 shrink-0 items-center justify-center rounded bg-surface-3 text-xs text-fg-subtle">{image.file}</div>
						{/if}
						<div class="flex min-w-0 flex-1 flex-col">
							<span class="text-sm text-fg">{ratioLabel(image.relative)}</span>
							<span class="text-xs text-fg-muted">{[hardestBand(image.bands), `${image.samples} samples`].filter(Boolean).join(' · ')}</span>
						</div>
						{#if image.itemId && losses.datasetId}
							<ActionButton onclick={() => onOpenDataset(losses.datasetId)}>Open the dataset</ActionButton>
						{:else}
							<span class="text-xs text-fg-subtle">No longer in the dataset</span>
						{/if}
					</li>
				{/each}
			</ul>
		{:else}
			<p class="text-sm text-fg-muted">No image learns slowly so far.</p>
		{/if}
	</section>
{/if}
