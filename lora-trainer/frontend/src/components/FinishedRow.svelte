<script>
	import { onDestroy, onMount } from 'svelte';
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';
	import { sampleImages } from '../lib/browser.js';
	import { getResult, getSample } from '../lib/client.js';
	import { coverSample } from '../lib/finished.js';

	let { api, card, current, onOpen } = $props();

	let cover = $state(null);
	const samples = sampleImages((name) => getSample(api, card.id, name));

	onMount(async () => {
		const result = await getResult(api, card.id);
		if (result.ok) cover = coverSample(result.data);
	});

	onDestroy(samples.release);
</script>

<li>
	<button type="button" class="flex w-full items-center gap-3 rounded-lg border p-2.5 text-left {current ? 'border-signal bg-signal/10' : 'border-line-strong bg-surface-2 hover:border-line-hover'}" aria-pressed={current} onclick={() => onOpen(card.id)}>
		<span class="flex h-16 w-16 shrink-0 items-center justify-center overflow-hidden rounded bg-surface-3 text-fg-subtle">
			{#if cover}<LoadedImage images={samples} source={cover} alt="" />{:else}<Icon name="image" />{/if}
		</span>
		<span class="flex min-w-0 flex-1 flex-col gap-0.5">
			<span class="flex items-baseline gap-2">
				<span class="truncate text-base font-semibold text-fg">{card.family}</span>
				<span class="ml-auto shrink-0 text-xs {card.exported ? 'text-success' : 'text-warning'}">{card.badge}</span>
			</span>
			<span class="truncate text-xs text-fg-muted" title={card.file}>{card.file}</span>
			<span class="text-xs text-fg-subtle">{[card.steps, card.when.date?.toLocaleString()].filter(Boolean).join(' · ')}</span>
		</span>
	</button>
</li>
