<script>
	import Fold from './Fold.svelte';
	import { createClock } from './clock.svelte.js';
	import { estimateRun, memoryOf, readyAt, sourceNote, spanText, totalText } from '../lib/estimate.js';

	let { training } = $props();

	const PARTS = { preparing: 'Preparing', training: 'Training', samples: 'Sample images' };
	const MINUTE = 60_000;
	const clock = createClock(MINUTE);

	const estimate = $derived(estimateRun(training.options, training.timing));
	const total = $derived(totalText(estimate));
	const ready = $derived(training.start.later ? null : readyAt(estimate, new Date(clock.now)));
	const readyText = $derived(ready ? [...new Set(ready.map((date) => date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })))].join(' to ') : '');
	const needs = $derived(training.base?.needs);
	const memory = $derived(memoryOf(needs, training.offer.freeVramMib, training.card?.total_mib));
	const rows = $derived([
		...(estimate ? Object.entries(PARTS).map(([name, label]) => [label, spanText(estimate[name]) || 'not timed yet']) : []),
		...(total && readyText ? [[estimate.missing.length ? 'Ready after' : 'Ready around', readyText]] : []),
		...(memory ? [['Video memory needed', `${memory.needed}${memory.estimated ? ', estimated' : ''}`]] : []),
		...(memory?.free ? [['Free now', memory.free]] : []),
		...(needs ? [['System memory', `at least ${needs.ram_gb} GB`]] : []),
		...(training.disk ? [['Disk', `${training.disk.needed}, ${training.disk.free} free`]] : [])
	]);
	const notes = $derived([total && estimate.missing.length ? `Not counted: ${estimate.missing.join(' and ')}.` : '', sourceNote(estimate, training.options, training.timing, training.card?.name), memory?.note].filter(Boolean));
</script>

{#if rows.length}
	<Fold title="Time and memory" text={training.card?.name ?? ''}>
		<dl class="col-span-2 flex flex-col gap-1 text-sm">
			{#each rows as [label, value] (label)}
				<div class="flex gap-2"><dt class="text-fg-muted">{label}</dt><dd class="ml-auto text-right text-fg">{value}</dd></div>
			{/each}
		</dl>
		{#each notes as note (note)}<p class="col-span-2 text-xs text-fg-muted">{note}</p>{/each}
	</Fold>
{/if}
