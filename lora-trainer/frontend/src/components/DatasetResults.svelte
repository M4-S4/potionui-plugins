<script>
	import EmptyState from './EmptyState.svelte';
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
	<EmptyState title="No result yet" text="A training of this dataset shows its checkpoints here once it ends." />
{/if}
{#if others.length}
	<RunsList runs={others} {onOpen} />
{/if}
