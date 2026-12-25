<script>
	import Block from './Block.svelte';
	import { estimateRun, totalText } from '../lib/estimate.js';
	import { CUSTOM, RECOMMENDED } from '../lib/presets.js';

	let { cards, chosen, timing, onChoose } = $props();

	const timeOf = (card) => (card.options && timing ? totalText(estimateRun(card.options, timing)) || 'Not timed yet' : '');
</script>

<Block title="What do you want?" plain>
	<div class="flex flex-col gap-2" role="radiogroup" aria-label="What do you want?">
		{#each cards as card (card.id)}
			<label class="flex items-center gap-3 rounded-lg border p-3 text-sm has-[:focus-visible]:ring-1 has-[:focus-visible]:ring-signal {card.options ? 'cursor-pointer hover:border-line-hover' : 'opacity-60'} {chosen === card.id ? 'border-signal bg-signal/10' : 'border-line-strong bg-surface-2'}">
				<input class="sr-only" type="radio" name="lt-preset" checked={chosen === card.id} disabled={!card.options} onchange={() => onChoose(card.id)} />
				<span class="flex min-w-0 flex-1 flex-col gap-0.5">
					<span class="flex items-center gap-2 font-semibold text-fg">{card.label}{#if card.id === RECOMMENDED}<span class="text-xs font-normal text-signal">Default</span>{/if}</span>
					<span class="text-xs text-fg-muted">{card.note}</span>
				</span>
				{#if card.options}
					<span class="flex shrink-0 flex-col items-end">
						{#if timeOf(card)}<span class="font-semibold text-fg">{timeOf(card)}</span>{/if}
						<span class="text-xs text-fg-muted">{card.options.max_steps} steps</span>
					</span>
				{/if}
			</label>
		{/each}
	</div>
	{#if chosen === CUSTOM}
		<p class="text-sm text-fg-muted">You changed the settings below. Choose a card to go back to its settings.</p>
	{/if}
</Block>
