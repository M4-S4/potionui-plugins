<script>
	import FinishedTrainings from './FinishedTrainings.svelte';
	import RunsList from './RunsList.svelte';
	import { hasResult, isLive } from '../lib/runs.js';

	let { api, datasetId, runs, onOpen } = $props();

	const finished = $derived(runs.filter(hasResult).length);
	const others = $derived(runs.filter((run) => !hasResult(run) && !isLive(run)));
</script>

{#if finished}
	<FinishedTrainings {api} {datasetId} count={finished} {onOpen} />
{:else}
	<div class="rounded-lg border border-dashed border-line-strong p-8 text-center text-sm text-fg-muted">
		<p class="font-medium text-fg">No result yet</p>
		<p>A training of this dataset shows its checkpoints here once it ends.</p>
	</div>
{/if}
{#if others.length}
	<RunsList runs={others} {onOpen} />
{/if}
