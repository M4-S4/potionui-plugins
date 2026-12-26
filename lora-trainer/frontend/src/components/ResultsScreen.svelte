<script>
	import { untrack } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import Bar from './Bar.svelte';
	import Block from './Block.svelte';
	import EmptyState from './EmptyState.svelte';
	import FinishedRow from './FinishedRow.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Pane from './Pane.svelte';
	import ResultScreen from './ResultScreen.svelte';
	import RunsList from './RunsList.svelte';
	import Screen from './Screen.svelte';
	import Stage from './Stage.svelte';
	import { listFinished } from '../lib/client.js';
	import { readFinished, showAllLabel } from '../lib/finished.js';
	import { hasResult, isLive } from '../lib/runs.js';
	import { RESULTS, resultView, runView } from '../lib/view.js';

	let { api, datasetId, runId, runs, onOpen, onOpenDataset, onChanged } = $props();

	let finished = $state.raw(readFinished(null));
	let opening = $state(null);
	let everything = $state(false);
	let loaded = $state(false);
	let loadError = $state('');

	const ended = $derived(runs.filter(hasResult).map(({ id, state }) => `${id}${state}`).join(' '));
	const others = $derived(runs.filter((run) => !hasResult(run) && !isLive(run)));
	const shown = $derived(runId ?? opening);

	$effect(() => {
		if (ended !== null) untrack(load);
	});

	async function load() {
		if (!datasetId) return;
		const result = await listFinished(api, datasetId, everything);
		if (result.ok) finished = readFinished(result.data);
		opening ??= finished.runs[0]?.id ?? null;
		loadError = result.ok ? '' : result.error.message;
		loaded = true;
	}

	function showAll() {
		everything = true;
		load();
	}
</script>

<Screen id={RESULTS}>
	<Pane label="Finished trainings">
		{#if loadError}
			<LoadFailure text={loadError} onRetry={load} />
		{:else if finished.runs.length}
			<Block title="Finished trainings" text={String(finished.total)} plain>
				<ul class="flex flex-col gap-2">
					{#each finished.runs as card (card.id)}
						<FinishedRow {api} {card} current={card.id === shown} onOpen={(id) => onOpen(resultView(id, datasetId))} />
					{/each}
				</ul>
				{#if finished.more && !everything}<div><ActionButton onclick={showAll}>{showAllLabel(finished.more)}</ActionButton></div>{/if}
			</Block>
		{/if}
		{#if others.length}<RunsList runs={others} {onOpen} />{/if}
	</Pane>
	{#if shown}
		{#key shown}
			<ResultScreen {api} runId={shown} {onOpenDataset} {onChanged} onRun={() => onOpen(runView(shown, datasetId))} />
		{/key}
	{:else}
		<Stage>
			{#if loaded}<EmptyState title="No result yet" text="A training of this dataset shows its checkpoints here once it ends." />{/if}
		</Stage>
		<Bar over="Results" title={loaded ? 'No result yet' : 'Loading…'} text="Launch a training in the Training tab" />
	{/if}
</Screen>
