<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';
	import Panel from './Panel.svelte';
	import { getFilm } from '../lib/client.js';
	import { promptChoices } from '../lib/portrait.js';

	let { api, run, onClose } = $props();

	let sample = $state(0);
	let url = $state('');
	let refusal = $state('');
	const choices = $derived(promptChoices(run.config));

	$effect(() => {
		const wanted = sample;
		let current = true;
		let made = '';
		url = '';
		refusal = '';
		getFilm(api, run.id, wanted).then((result) => {
			if (!current) return;
			if (result.ok) url = made = URL.createObjectURL(result.data);
			else refusal = result.error.message;
		});
		return () => {
			current = false;
			if (made) URL.revokeObjectURL(made);
		};
	});
</script>

{#snippet close()}<ActionButton onclick={onClose}>Close</ActionButton>{/snippet}

<Panel title="Film of the training" actions={close}>
	<p class="text-sm text-fg-muted">The same sample from the first step to the last. Only real samples, faded into each other.</p>
	<div class="flex flex-wrap items-start gap-4">
		<div class="flex aspect-square w-full max-w-md items-center justify-center overflow-hidden rounded-lg border border-line bg-surface-2">
			{#if url}
				<video src={url} class="h-full w-full object-contain" controls autoplay loop muted playsinline></video>
			{:else if !refusal}
				<span class="text-sm text-fg-muted" role="status">Making the film…</span>
			{/if}
		</div>
		<div class="flex flex-col items-start gap-2">
			{#if choices.length > 1}
				{#each choices as choice (choice.id)}
					<ActionButton pressed={choice.id === sample} onclick={() => (sample = choice.id)}>{choice.label}</ActionButton>
				{/each}
			{/if}
			{#if url}<a class="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-accent-contrast hover:bg-accent-hover" href={url} download="training-{run.id}-{sample + 1}.mp4">Download</a>{/if}
		</div>
	</div>
	{#if refusal}<Notice tone="danger" text={refusal} />{/if}
</Panel>
