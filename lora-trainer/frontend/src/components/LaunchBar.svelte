<script>
	import ActionButton from './ActionButton.svelte';
	import Bar from './Bar.svelte';
	import BarFact from './BarFact.svelte';
	import Icon from './Icon.svelte';
	import Popover from './Popover.svelte';
	import { FIELD, LABEL } from './field.js';
	import { estimateRun, memoryOf, totalText } from '../lib/estimate.js';

	let { training, dataset, cover, thumbnails } = $props();

	let anchor = $state(null);
	let later = $state(false);
	const total = $derived(totalText(estimateRun(training.options, training.timing)));
	const memory = $derived(memoryOf(training.base?.needs, training.offer.freeVramMib, training.card?.total_mib));
	const status = $derived(training.status);
</script>

<Bar images={thumbnails} source={cover} over={[dataset.name, training.family].filter(Boolean).join(' · ')} title={status.title} text={status.text} tone={status.tone}>
	{#snippet center()}
		<ActionButton disabled={!training.canLaunch} onclick={training.runCheck}>Only check</ActionButton>
		<button
			type="button"
			class="flex h-14 min-w-14 items-center justify-center gap-2 rounded-full bg-accent px-5 text-base font-semibold text-accent-contrast hover:bg-accent-hover disabled:cursor-not-allowed disabled:opacity-50"
			disabled={!training.canLaunch}
			onclick={training.launch}
		>
			<Icon name="play" />{training.launchLabel}
		</button>
		<div bind:this={anchor}><ActionButton pressed={training.start.later} onclick={() => (later = !later)}>Start later</ActionButton></div>
	{/snippet}
	{#snippet side()}
		{#if training.base}<BarFact label="Time" value={total || 'Not timed yet'} />{/if}
		{#if memory}<BarFact label="Video memory" value={[memory.needed, memory.total && `of ${memory.total}`].filter(Boolean).join(' ')} percent={memory.percent} tone={memory.tone} />{/if}
	{/snippet}
</Bar>
{#if later}
	<Popover label="Start later" {anchor} width={340} above onClose={() => (later = false)}>
		<div class="flex flex-col gap-3 p-4">
			<label class="flex items-center gap-2 text-sm text-fg">
				<input type="checkbox" bind:checked={training.start.later} />
				Start later
			</label>
			<label class={LABEL}>
				Not before
				<input class={FIELD} type="datetime-local" disabled={!training.start.later} bind:value={training.start.at} />
			</label>
			<label class={LABEL}>
				Once the graphics card has been free for (minutes)
				<input class={FIELD} type="number" min="0" max="1440" step="1" disabled={!training.start.later} bind:value={training.start.idleMinutes} />
			</label>
		</div>
	</Popover>
{/if}
