<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import CheckpointRow from './CheckpointRow.svelte';
	import ExtendPanel from './ExtendPanel.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import Bar from './Bar.svelte';
	import BarFact from './BarFact.svelte';
	import FilmPanel from './FilmPanel.svelte';
	import Icon from './Icon.svelte';
	import Panel from './Panel.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import SampleViewer from './SampleViewer.svelte';
	import ScoreBars from './ScoreBars.svelte';
	import SlowImages from './SlowImages.svelte';
	import Stage from './Stage.svelte';
	import TestPreview from './TestPreview.svelte';
	import { FIELD } from './field.js';
	import { ask, fail, pollEvery, sampleImages, tell } from '../lib/browser.js';
	import { NO_SCORE, checkpointRows, peopleNote, pickedCheckpoint, scoreMeaning, scoreNote } from '../lib/checkpoints.js';
	import { computeScores, deleteCheckpoints, drawSamples, exportRun, getResult, getSample, mergeCheckpoints, refineScore, startLoadTest } from '../lib/client.js';
	import { EXPORT, exportNotes, exportReady, exportTitle, nameHint } from '../lib/export.js';
	import { freedNote } from '../lib/cleanup.js';
	import { addedStepsFailed } from '../lib/extend.js';
	import { coverSample, stepsText, trainedOn } from '../lib/finished.js';
	import { sampleProfileNote } from '../lib/format.js';
	import { LOAD_TEST_POLL_MS, loadTestState, testAction } from '../lib/loadTest.js';
	import { mergeLabel, mergeReady, mergeShown, toggleTicked } from '../lib/merge.js';
	import { removalConfirm, removalLabel } from '../lib/removal.js';
	import { renderFinished, renderState } from '../lib/renders.js';
	import { resultActions } from '../lib/runs.js';
	import { resultRounds } from '../lib/viewer.js';

	let { api, runId, onRun, onOpenDataset, onChanged } = $props();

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
	let opened = $state('');
	let enlarged = $state(null);
	let removals = $state(0);

	const samples = sampleImages((sample) => getSample(api, runId, sample));
	const poller = pollEvery(LOAD_TEST_POLL_MS, step);
	const actions = $derived(data && resultActions(data));
	const rows = $derived(data ? checkpointRows(data) : []);
	const picked = $derived(data && pickedCheckpoint(data, chosen));
	const failure = $derived(addedStepsFailed(data));
	const model = $derived(data && trainedOn(data));
	const row = $derived(rows.find(({ id }) => id === picked) ?? null);
	const trial = $derived(data && testAction(data, picked, name));
	const hint = $derived(nameHint(name));
	const locked = $derived(busy || scoring);
	const toggle = (panel) => (opened = opened === panel ? '' : panel);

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
		onChanged();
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
	async function remove(ids) {
		if (!(await ask(removalConfirm(data, ids)))) return;
		busy = true;
		const result = await deleteCheckpoints(api, runId, ids);
		busy = false;
		if (result.ok) {
			const { freed_bytes: bytes, ...changed } = result.data;
			data = { ...data, ...changed };
			tell('success', freedNote({ bytes }));
		} else {
			fail(result.error);
			poller.poll();
		}
		ticked = ticked.filter((id) => !ids.includes(id));
		if (ids.includes(chosen)) chosen = null;
		removals += 1;
	}

	const render = (call, checkpointId) => update(call, checkpointId, poller.poll);
</script>

{#snippet stageActions()}
	<ActionButton onclick={onRun}>Training journal</ActionButton>
	{#if rows.length}<ActionButton pressed={opened === 'film'} onclick={() => toggle('film')}><Icon name="play" size="h-3 w-3" />Film</ActionButton>{/if}
	{#if actions.export && data.extension}<ActionButton pressed={opened === 'steps'} onclick={() => toggle('steps')}><Icon name="plus" size="h-3.5 w-3.5" />Add steps</ActionButton>{/if}
{/snippet}

<Stage title={data ? [model.family, stepsText(data)].filter(Boolean).join(' · ') : 'Result'} text={data ? ['Trained on', model.file, model.size && `(${model.size})`].filter(Boolean).join(' ') : ''} actions={data ? stageActions : undefined}>
	{#if loadError}
		<LoadFailure text={loadError} onRetry={poller.poll} />
	{:else if data}
		{#if pollError}<LoadFailure text={pollError} onRetry={poller.poll} />{/if}
		{#if failure}<Notice tone="danger" text={failure} />{/if}
		{#if refusal}<Notice tone="danger" text={refusal} />{/if}
		{#if opened === 'film'}<FilmPanel {api} run={data} onClose={() => (opened = '')} />{/if}
		{#if opened === 'steps'}<ExtendPanel {api} run={data} onQueued={onRun} />{/if}
		{#if data.load_test}
			<div class="rounded-lg border border-line bg-surface-1 p-3"><TestPreview {api} run={data} /></div>
		{/if}
		{#if rows.length}
			<div class="flex flex-wrap items-end gap-x-6 gap-y-3 rounded-lg border border-line bg-surface-1 p-3">
				<ScoreBars {data} {picked} onpick={(id) => (chosen = id)} />
				<p class="min-w-60 flex-1 text-xs text-fg-muted">
					{#if scoring}Scoring the checkpoints… {/if}{scoreMeaning(data)} The light band is its margin of error: two rows whose bands overlap cannot be told
					apart. Refine the score to narrow it. {peopleNote(data)} {sampleProfileNote(data.config?.samples)}
				</p>
			</div>
		{/if}
		{#if note}<Notice tone="warning" text={note} />{/if}
		{#if actions.export && mergeShown(data, ticked)}
			<div class="flex flex-wrap items-center gap-3 rounded-lg border border-line bg-surface-2 px-3 py-2">
				<span class="mr-auto text-sm text-fg-muted">Merge averages the selected steps with equal weights. The merge appears in the list without samples: draw them to see and score it.</span>
				<ActionButton variant="danger" disabled={busy || !mergeReady(data, ticked)} onclick={() => remove(ticked)}>{removalLabel(ticked.length)}</ActionButton>
				<ActionButton disabled={busy || !mergeReady(data, ticked)} onclick={merge}>{mergeLabel(data, ticked)}</ActionButton>
			</div>
		{/if}
		{#if rows.length}
			<ol class="flex flex-col gap-2">
				{#each rows as row (row.id)}
					<CheckpointRow
						{row}
						picked={picked === row.id}
						ticked={ticked.includes(row.id)}
						mergeable={actions.export && row.mergeable}
						{locked}
						{samples}
						onPick={() => (chosen = row.id)}
						onOpen={(name) => (enlarged = name)}
						onTick={() => (ticked = toggleTicked(rows, ticked, row.id))}
						onDraw={() => render(drawSamples, row.id)}
						onRefine={() => render(refineScore, row.id)}
						onRemove={() => remove([row.id])}
					/>
				{/each}
			</ol>
		{:else}
			<p class="text-sm text-fg-muted">This run saved no checkpoint, so there is nothing to export.</p>
		{/if}
		{#if actions.exported}
			<Panel title="Exported" gap="gap-2">
				{#each exportNotes(data) as line (line)}
					<p class="text-sm text-fg">{line}</p>
				{/each}
			</Panel>
		{/if}
		<SlowImages {api} {runId} step={data.step} {onOpenDataset} />
	{/if}
</Stage>
<Bar images={samples} source={row?.samples[0]?.name ?? (data && coverSample(data))} over={model?.family ?? 'Result'} title={data ? exportTitle(data, picked) : 'Loading…'} text={actions?.export ? hint.text : ''} tone={hint.error ? 'danger' : 'muted'}>
	{#snippet center()}
		{#if actions?.export && rows.length}
			<input class="{FIELD} max-w-56" aria-label="Name of the file" placeholder="Name of the file" bind:value={name} autocomplete="off" spellcheck="false" />
			<ActionButton disabled={locked || !trial.ready} onclick={() => tryLoRA(trial.exportFirst)}>{trial.label}</ActionButton>
			<ActionButton variant="primary" disabled={locked || !exportReady(data, picked, name)} onclick={exportChoice}>{EXPORT}</ActionButton>
		{/if}
	{/snippet}
	{#snippet side()}
		{#if row}<BarFact label="Likeness" value={[row.score || NO_SCORE, row.margin].filter(Boolean).join(' ')} />{/if}
		{#if actions?.purge}{#key removals}<PurgePanel {api} run={data} compact />{/key}{/if}
	{/snippet}
</Bar>
{#if enlarged && data}<SampleViewer rounds={resultRounds(data)} images={samples} bind:name={enlarged} {picked} onChoose={(id) => (chosen = id)} />{/if}
