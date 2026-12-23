<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { extendRun } from '../lib/client.js';
	import { DEFAULT_ADDED, extensionView } from '../lib/extend.js';

	let { api, run, onQueued } = $props();

	let added = $state(DEFAULT_ADDED);
	let busy = $state(false);
	let refusal = $state('');

	const view = $derived(extensionView(run.extension, added));

	async function extend() {
		busy = true;
		const result = await extendRun(api, run.id, added);
		busy = false;
		if (result.ok) onQueued();
		else refusal = result.error.message;
	}
</script>

{#if view}
	<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
		<h2 class="text-md font-semibold text-fg">Add steps</h2>
		{#if view.refusal}
			<p class="text-sm text-fg-muted">{view.refusal}</p>
		{:else}
			<p class="text-sm text-fg-muted">Train this run further on the same images, exactly from where it stopped. Its checkpoints, scores and exported file stay.</p>
			<div class="flex flex-wrap items-end gap-3">
				<label class={LABEL}>
					Steps to add
					<input class={FIELD} type="number" min="1" max={run.extension.max_added} step="1" bind:value={added} />
				</label>
				<ActionButton disabled={busy || !view.ready} onclick={extend}>Add steps</ActionButton>
			</div>
			<p class={view.error ? FIELD_ERROR : 'text-xs text-fg-subtle'}>{view.error || view.note}</p>
		{/if}
		{#if refusal}
			<Notice tone="danger" text={refusal} />
		{/if}
	</section>
{/if}
