<script>
	import { onMount } from 'svelte';
	import LoadFailure from './LoadFailure.svelte';
	import { listRuns } from '../lib/client.js';
	import { runSummary, waitText } from '../lib/runs.js';
	import { openRun } from '../lib/view.js';

	let { api, onOpen } = $props();

	let runs = $state.raw([]);
	let loaded = $state(false);
	let loadError = $state('');

	onMount(load);

	async function load() {
		const result = await listRuns(api);
		loaded = true;
		if (result.ok) runs = (result.data ?? []).map((run) => ({ id: run.id, view: openRun(run), summary: runSummary(run) }));
		loadError = result.ok ? '' : result.error.message;
	}
</script>

<section class="flex flex-col gap-4">
	<h2 class="text-lg font-semibold text-fg">Runs</h2>
	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if loaded && !runs.length}
		<p class="rounded-lg border border-dashed border-line-strong p-6 text-center text-sm text-fg-muted">No run yet. Open a dataset to train a LoRA with it.</p>
	{:else if runs.length}
		<ul class="flex flex-col divide-y divide-line rounded-lg border border-line bg-surface-1">
			{#each runs as { id, view, summary } (id)}
				<li>
					<button type="button" class="flex w-full flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-left hover:bg-surface-2" onclick={() => onOpen(view)}>
						{#if summary.dataset}<span class="font-medium text-fg">{summary.dataset}</span>{/if}
						<span class="{summary.dataset ? 'text-sm text-fg-muted' : 'font-medium text-fg'}">{summary.state}</span>
						<span class="text-sm text-fg-muted">{summary.step}</span>
						{#if summary.queue}<span class="text-sm text-fg-muted">{summary.queue}</span>{/if}
						{#if summary.wait}<span class="text-sm text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</span>{/if}
						{#if summary.created}<span class="ml-auto text-xs text-fg-subtle">Created {summary.created.toLocaleString()}</span>{/if}
					</button>
				</li>
			{/each}
		</ul>
	{/if}
</section>
