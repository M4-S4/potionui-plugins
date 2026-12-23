<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';
	import { FIELD, LABEL } from './field.js';
	import { estimateRun, memoryOf, readyAt, shares, sourceNote, spanText, totalText } from '../lib/estimate.js';

	let { options, timing, card, needs, freeMib, disk, start = $bindable(), busy, launchLabel, canLaunch, verdict, onCheck, onLaunch } = $props();

	const PARTS = { preparing: ['Preparing', 'bg-viz-5'], training: ['Training', 'bg-viz-1'], samples: ['Sample images', 'bg-viz-2'] };
	const BARS = { success: 'bg-success', warning: 'bg-warning', danger: 'bg-danger', muted: 'bg-fg-muted' };
	const NOTES = { success: 'text-fg-muted', muted: 'text-fg-muted', warning: 'text-warning', danger: 'text-danger' };
	const MINUTE = 60_000;

	let now = $state.raw(new Date());

	$effect(() => {
		const clock = setInterval(() => (now = new Date()), MINUTE);
		return () => clearInterval(clock);
	});

	const estimate = $derived(estimateRun(options, timing));
	const total = $derived(totalText(estimate));
	const ready = $derived(start.later ? null : readyAt(estimate, now));
	const memory = $derived(memoryOf(needs, freeMib, card?.total_mib));
	const clockTime = (date) => date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
	const readyText = $derived(ready ? [...new Set(ready.map(clockTime))].join(' to ') : '');
</script>

<aside class="flex flex-col gap-4 rounded-lg border border-line bg-surface-1 p-4 lg:sticky lg:top-4 lg:self-start" aria-label="Summary of the run">
	<section class="flex flex-col gap-2">
		<h2 class="text-sm text-fg-muted">{total && readyText ? `Ready ${estimate.missing.length ? 'after' : 'around'} ${readyText}` : 'Time'}</h2>
		<p class="text-xl font-semibold text-fg">{total || (timing ? 'Not timed yet' : 'Choose a base model')}</p>
		{#if total}
			<div class="flex h-2 gap-0.5 overflow-hidden rounded-full" aria-hidden="true">
				{#each shares(estimate) as { name, percent } (name)}
					<span class={PARTS[name][1]} style="width: {percent}%"></span>
				{/each}
			</div>
		{/if}
		{#if estimate}
			<dl class="flex flex-col gap-1 text-sm">
				{#each Object.entries(PARTS) as [name, [label, color]] (name)}
					<div class="flex items-center gap-2">
						<span class="h-2 w-2 shrink-0 rounded-full {color}" aria-hidden="true"></span>
						<dt class="text-fg-muted">{label}</dt>
						<dd class="ml-auto text-right text-fg">{spanText(estimate[name]) || 'not timed yet'}</dd>
					</div>
				{/each}
			</dl>
			{#if total && estimate.missing.length}
				<p class="text-xs text-fg-muted">Not counted: {estimate.missing.join(' and ')}.</p>
			{/if}
			<p class="text-xs text-fg-muted">{sourceNote(estimate, options, timing, card?.name)}</p>
		{/if}
	</section>

	{#if memory}
		<section class="flex flex-col gap-2 border-t border-line pt-3 text-sm">
			<h2 class="text-fg-muted">This server{card?.name ? `, ${card.name}` : ''}</h2>
			{#if memory.percent !== null}
				<div class="h-2 overflow-hidden rounded-full bg-surface-3" aria-hidden="true">
					<div class="h-full rounded-full {BARS[memory.tone]}" style="width: {memory.percent}%"></div>
				</div>
			{/if}
			<dl class="flex flex-col gap-1">
				<div class="flex gap-2"><dt class="text-fg-muted">Video memory needed</dt><dd class="ml-auto text-right text-fg">{memory.needed}{memory.estimated ? ', estimated' : ''}</dd></div>
				{#if memory.free}<div class="flex gap-2"><dt class="text-fg-muted">Free now</dt><dd class="ml-auto text-right text-fg">{memory.free}{memory.total ? ` of ${memory.total}` : ''}</dd></div>{/if}
				<div class="flex gap-2"><dt class="text-fg-muted">System memory</dt><dd class="ml-auto text-right text-fg">at least {needs.ram_gb} GB</dd></div>
				{#if disk}<div class="flex gap-2"><dt class="text-fg-muted">Disk</dt><dd class="ml-auto text-right text-fg">{disk.needed}, {disk.free} free</dd></div>{/if}
			</dl>
			{#if memory.note}<p class="text-xs {NOTES[memory.tone]}">{memory.note}</p>{/if}
		</section>
	{/if}

	<section class="flex flex-col gap-3 border-t border-line pt-3">
		{#if verdict}<Notice tone={verdict.tone} text={verdict.text} />{/if}
		<ActionButton variant="primary" wide disabled={busy !== '' || !canLaunch} onclick={onLaunch}>{busy || launchLabel}</ActionButton>
		<label class="flex items-center gap-2 text-sm text-fg-muted">
			<input type="checkbox" bind:checked={start.later} />
			Start later
		</label>
		{#if start.later}
			<label class={LABEL}>
				Not before
				<input class={FIELD} type="datetime-local" bind:value={start.at} />
			</label>
			<label class={LABEL}>
				Once the graphics card has been free for (minutes)
				<input class={FIELD} type="number" min="0" max="1440" step="1" bind:value={start.idleMinutes} />
			</label>
		{/if}
		<p class="text-xs text-fg-muted">
			Launch checks the images first, and stops there if something needs your attention.
			<button type="button" class="underline hover:text-fg disabled:opacity-50" disabled={busy !== '' || !canLaunch} onclick={onCheck}>Only check</button>
		</p>
	</section>
</aside>
