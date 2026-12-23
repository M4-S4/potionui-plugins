<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import CheckpointRow from './CheckpointRow.svelte';
	import ExtendPanel from './ExtendPanel.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import Panel from './Panel.svelte';
	import ResultBar from './ResultBar.svelte';
	import ScoreBars from './ScoreBars.svelte';
	import SlowImages from './SlowImages.svelte';
	import { fail, pollEvery, sampleImages } from '../lib/browser.js';
	import { checkpointRows, pickedCheckpoint, scoreNote } from '../lib/checkpoints.js';
	import { computeScores, drawSamples, exportRun, getResult, getSample, mergeCheckpoints, refineScore, startLoadTest } from '../lib/client.js';
	import { exportNotes } from '../lib/export.js';
	import { addedStepsFailed } from '../lib/extend.js';
	import { sampleProfileNote } from '../lib/format.js';
	import { LOAD_TEST_POLL_MS, loadTestState } from '../lib/loadTest.js';
	import { toggleTicked } from '../lib/merge.js';
	import { renderFinished, renderState } from '../lib/renders.js';
	import { resultActions, runSummary } from '../lib/runs.js';

	let { api, runId, onBack, onRun, onOpenDataset, onResults } = $props();

	let data = $state.raw(null);
	let loadError = $state('');
	let pollError = $state('');
	let note = $state('');
	let chosen = $state(null);
	let name = $state('');
	let refusal = $state('');
	let busy = $state(false);
	let scoring = $state(false);
	let ticked = $state.raw([]);

	const samples = sampleImages((sample) => getSample(api, runId, sample));
	const poller = pollEvery(LOAD_TEST_POLL_MS, step);
	const summary = $derived(data && runSummary(data));
	const actions = $derived(data && resultActions(data));
	const rows = $derived(data ? checkpointRows(data) : []);
	const picked = $derived(data && pickedCheckpoint(data, chosen));
	const failure = $derived(addedStepsFailed(data));

	onMount(() => {
		poller.poll();
		score();
	});

	onDestroy(() => {
		poller.close();
		samples.release();
	});

	async function step() {
		const found = await getResult(api, runId);
		if (poller.closed()) return false;
		const before = data?.render;
		if (found.ok) data = found.data;
		loadError = data ? '' : found.error.message;
		pollError = found.ok ? '' : found.error.message;
		if (renderFinished(before, data?.render)) score();
		return loadTestState(data?.load_test).live || renderState(data?.render).live;
	}

	async function score() {
		scoring = true;
		const result = await computeScores(api, runId);
		scoring = false;
		if (poller.closed()) return;
		if (!result.ok) return fail(result.error);
		data = result.data;
		note = scoreNote(result.data);
	}

	async function exportPicked() {
		refusal = '';
		const result = await exportRun(api, runId, picked, name);
		if (!result.ok) {
			refusal = result.error.message;
			return false;
		}
		data = { ...data, ...result.data, load_test: null };
		return true;
	}

	async function exportChoice() {
		busy = true;
		const exported = await exportPicked();
		busy = false;
		if (exported) poller.poll();
	}

	async function tryLoRA(exportFirst) {
		busy = true;
		if (exportFirst && !(await exportPicked())) {
			busy = false;
			return;
		}
		const result = await startLoadTest(api, runId);
		busy = false;
		if (result.ok) data = { ...data, load_test: result.data };
		else fail(result.error);
		poller.poll();
	}

	async function update(call, argument, done) {
		busy = true;
		const result = await call(api, runId, argument);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = result.data;
		done();
	}

	const merge = () => update(mergeCheckpoints, ticked, () => (ticked = []));
	const render = (call, checkpointId) => update(call, checkpointId, poller.poll);
</script>

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>All datasets</ActionButton>
		{#if data?.dataset_id}<ActionButton onclick={() => onResults(data.dataset_id)}>Back to the dataset</ActionButton>{/if}
		<ActionButton onclick={onRun}>Back to the run</ActionButton>
		{#if summary}
			<div class="flex min-w-0 flex-1 flex-col">
				<h1 class="truncate text-lg font-semibold text-fg">Result · {summary.state}</h1>
				<p class="text-xs text-fg-muted">{summary.step}</p>
			</div>
		{/if}
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={poller.poll} />
	{:else if data}
		{#if pollError}
			<LoadFailure text={pollError} onRetry={poller.poll} />
		{/if}

		{#if failure}
			<Notice tone="danger" text={failure} />
		{/if}

		{#if rows.length}
			<ResultBar
				{api}
				run={data}
				{actions}
				{picked}
				bind:name
				{ticked}
				{busy}
				{scoring}
				{refusal}
				onExport={exportChoice}
				onTest={tryLoRA}
				onMerge={merge}
			/>
			<div class="rounded-lg border border-line bg-surface-1 p-3">
				<ScoreBars {data} {picked} onpick={(id) => (chosen = id)} />
			</div>
		{/if}

		<section class="flex flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				{#if rows.length}
					<p class="mr-auto text-xs text-fg-muted">Every checkpoint with all its images. Click a row to pick it for Export and Test. Drawing uses the graphics card, one at a time. {sampleProfileNote(data.config?.samples)}</p>
				{/if}
				{#if scoring}<span class="text-xs text-fg-muted">Scoring the checkpoints…</span>{/if}
			</div>
			{#if note}
				<Notice tone="warning" text={note} />
			{/if}
			{#if rows.length}
				<ol class="flex flex-col gap-2">
					{#each rows as row (row.id)}
						<CheckpointRow
							{row}
							picked={picked === row.id}
							ticked={ticked.includes(row.id)}
							mergeable={actions.export && row.mergeable}
							locked={busy || scoring}
							{samples}
							onPick={() => (chosen = row.id)}
							onTick={() => (ticked = toggleTicked(rows, ticked, row.id))}
							onDraw={() => render(drawSamples, row.id)}
							onRefine={() => render(refineScore, row.id)}
						/>
					{/each}
				</ol>
				<p class="text-xs text-fg-muted">
					Score = likeness of the samples to the faces of the dataset. The light band is its margin of error: two rows whose bands overlap cannot be told apart. Refine the
					score to narrow it.
				</p>
			{:else}
				<p class="text-sm text-fg-muted">This run saved no checkpoint, so there is nothing to export.</p>
			{/if}
		</section>

		{#if actions.exported}
			<Panel title="Exported" gap="gap-2">
				{#each exportNotes(data) as line (line)}
					<p class="text-sm text-fg">{line}</p>
				{/each}
			</Panel>
		{/if}

		{#if actions.export}
			<ExtendPanel {api} run={data} onQueued={onRun} />
		{/if}

		<SlowImages {api} {runId} step={data.step} {onOpenDataset} />
	{/if}
</section>
