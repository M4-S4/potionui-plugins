<script>
	import { estimateRun, totalText } from '../lib/estimate.js';
	import { CUSTOM, RECOMMENDED } from '../lib/presets.js';

	let { cards, chosen, timing, onChoose } = $props();

	const timeOf = (card) => (card.options && timing ? totalText(estimateRun(card.options, timing)) || 'Not timed yet' : '');
</script>

<fieldset class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
	<legend class="sr-only">What do you want?</legend>
	<h2 class="text-md font-semibold text-fg">What do you want?</h2>
	<div class="grid gap-3 sm:grid-cols-3">
		{#each cards as card (card.id)}
			<label class="flex flex-col gap-1 rounded-md border p-3 text-sm has-[:focus-visible]:ring-1 has-[:focus-visible]:ring-accent {card.options ? 'cursor-pointer hover:border-line-hover' : 'opacity-60'} {chosen === card.id ? 'border-accent bg-accent/10' : 'border-line'}">
				<input class="sr-only" type="radio" name="lt-preset" checked={chosen === card.id} disabled={!card.options} onchange={() => onChoose(card.id)} />
				<span class="font-semibold text-fg">{card.label}</span>
				{#if timeOf(card)}<span class="text-lg font-semibold text-fg">{timeOf(card)}</span>{/if}
				<span class="text-xs text-fg-muted">{card.note}</span>
				{#if card.options}<span class="text-xs text-fg-muted">{card.options.max_steps} steps</span>{/if}
				{#if card.id === RECOMMENDED}<span class="text-xs text-accent">Default</span>{/if}
			</label>
		{/each}
	</div>
	{#if chosen === CUSTOM}
		<p class="text-sm text-fg-muted">You changed the settings below. Choose a card to go back to its settings.</p>
	{/if}
</fieldset>
