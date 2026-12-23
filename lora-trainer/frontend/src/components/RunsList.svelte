<script>
	import { runSummary } from '../lib/runs.js';
	import { openRun } from '../lib/view.js';

	let { runs, onOpen } = $props();

	const rows = $derived(runs.map((run) => ({ id: run.id, view: openRun(run), summary: runSummary(run) })));
</script>

<section class="flex flex-col gap-4">
	<h2 class="text-lg font-semibold text-fg">Runs without a result</h2>
	<ul class="flex flex-col divide-y divide-line rounded-lg border border-line bg-surface-1">
		{#each rows as { id, view, summary } (id)}
			<li>
				<button type="button" class="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-left hover:bg-surface-2" onclick={() => onOpen(view)}>
					<span class="font-medium text-fg">{summary.state}</span>
					<span class="text-sm text-fg-muted">{summary.step}</span>
					{#if summary.created}<span class="ml-auto text-xs text-fg-subtle">Created {summary.created.toLocaleString()}</span>{/if}
				</button>
			</li>
		{/each}
	</ul>
</section>
