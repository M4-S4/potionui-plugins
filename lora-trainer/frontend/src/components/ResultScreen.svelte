<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import ExtendPanel from './ExtendPanel.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import ScoreBars from './ScoreBars.svelte';
	import SlowImages from './SlowImages.svelte';
	import SampleImage from './SampleImage.svelte';
	import TestPreview from './TestPreview.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { computeScores, drawSamples, exportRun, getResult, getSample, mergeCheckpoints, refineScore, startLoadTest } from '../lib/client.js';
	import { addedStepsFailed } from '../lib/extend.js';
	import { toast } from '../lib/host.js';
	import { sampleProfileNote } from '../lib/format.js';
	import { createSampleImages } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import {
		LOAD_TEST_POLL_MS,
		NO_SCORE,
		checkpointRows,
		exportNotes,
		exportReady,
		EXPORT,
		exportTitle,
		loadTestState,
		mergeLabel,
		mergeReady,
		mergeShown,
		nameHint,
		pickedCheckpoint,
		renderFinished,
		renderState,
		scoreNote,
		testAction
	} from '../lib/result.js';
	import { resultActions, runSummary } from '../lib/runs.js';

	let { api, runId, onBack, onRun, onOpenDataset, onResults } = $props();

	const TONES = { success: 'text-success', accent: 'text-accent', muted: 'text-fg-muted', subtle: 'text-fg-subtle' };
	const SMALL_BUTTON =
		'rounded-md border border-line-strong bg-surface-2 px-2 py-1 text-xs text-fg transition-colors hover:border-line-hover disabled:cursor-not-allowed disabled:opacity-50';
	const KEEP_PICK = 'input, label';

	let data = $state.raw(null);
	let loadError = $state('');
	let pollError = $state('');
	let note = $state('');
	let chosen = $state(null);
	let name = $state('');
	let refusal = $state('');
	let busy = $state(false);
	let scoring = $state(false);
	let ticked = $state([]);

	const samples = createSampleImages((sample) => getSample(api, runId, sample), {
		create: (blob) => URL.createObjectURL(blob),
		revoke: (url) => URL.revokeObjectURL(url)
	});
	const poller = createPoller(step, { set: (callback, delay) => setTimeout(callback, delay), clear: (id) => clearTimeout(id) }, LOAD_TEST_POLL_MS);
	const host = () => window.__potionui;
	const fail = (error) => toast(host(), 'error', error.message);
	const summary = $derived(data ? runSummary(data) : null);
	const actions = $derived(data ? resultActions(data) : null);
	const rows = $derived(data ? checkpointRows(data) : []);
	const picked = $derived(data ? pickedCheckpoint(data, chosen) : null);
	const trial = $derived(data ? testAction(data, picked, name) : null);
	const hint = $derived(nameHint(name));

	onMount(() => {
		poller.poll();
		score();
	});

	onDestroy(() => {
		poller.close();
		samples.release();
	});

	function pickOn(id) {
		return (node) => {
			const pick = (event) => {
				if (!event.target.closest(KEEP_PICK)) chosen = id;
			};
			node.addEventListener('click', pick);
			return () => node.removeEventListener('click', pick);
		};
	}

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

	async function tryLoRA() {
		busy = true;
		if (trial.exportFirst && !(await exportPicked())) {
			busy = false;
			return;
		}
		const result = await startLoadTest(api, runId);
		busy = false;
		if (result.ok) data = { ...data, load_test: result.data };
		else fail(result.error);
		poller.poll();
	}

	async function merge() {
		busy = true;
		const result = await mergeCheckpoints(api, runId, ticked);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = result.data;
		ticked = [];
	}

	async function render(send, checkpointId) {
		busy = true;
		const result = await send(api, runId, checkpointId);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = result.data;
		poller.poll();
	}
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

		{#if addedStepsFailed(data)}
			<Notice tone="danger" text={addedStepsFailed(data)} />
		{/if}

		{#if rows.length}
			<div class="lt-sticky flex flex-col gap-2 rounded-lg border border-line-strong bg-surface-1 p-3">
				<div class="flex flex-wrap items-start gap-3">
					<div class="flex min-w-0 flex-1 flex-col gap-2">
						<h2 class="truncate text-sm font-medium text-fg">{exportTitle(data, picked)}</h2>
						{#if actions.export}
							<div class="flex flex-wrap items-end gap-3">
								<label class="{LABEL} lt-name">
									Name
									<input class={FIELD} bind:value={name} autocomplete="off" spellcheck="false" />
								</label>
								<span class="lt-button"><ActionButton variant="primary" disabled={busy || scoring || !exportReady(data, picked, name)} onclick={exportChoice}>{EXPORT}</ActionButton></span>
								<span class="lt-button"><ActionButton disabled={busy || scoring || !trial.ready} onclick={tryLoRA}>{trial.label}</ActionButton></span>
							</div>
						{/if}
					</div>
					<div class="lt-test">
						<TestPreview {api} run={data} />
					</div>
				</div>
				{#if actions.export || actions.purge}
					<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
						<span class="mr-auto {hint.error ? FIELD_ERROR : 'text-xs text-fg-subtle'}">{actions.export ? hint.text : ''}</span>
						{#if actions.export && mergeShown(data, ticked)}
							<span class="text-xs text-fg-muted">Average the ticked steps with equal weights. The merge appears in the list without samples: draw them to see and score it.</span>
							<ActionButton disabled={busy || !mergeReady(data, ticked)} onclick={merge}>{mergeLabel(data, ticked)}</ActionButton>
						{/if}
						{#if actions.purge}
							<PurgePanel {api} run={data} compact />
						{/if}
					</div>
				{/if}
				{#if refusal}
					<Notice tone="danger" text={refusal} />
				{/if}
			</div>
			<div class="rounded-lg border border-line bg-surface-1 p-3">
				<ScoreBars {data} {picked} onpick={(id) => (chosen = id)} />
			</div>
		{/if}

		<section class="flex flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				{#if rows.length}
					<p class="mr-auto text-xs text-fg-muted">Every checkpoint with all its images. Click a row to pick it for Export and Test. Drawing uses the graphics card, one at a time. {sampleProfileNote(data?.config?.samples)}</p>
				{/if}
				{#if scoring}<span class="text-xs text-fg-muted">Scoring the checkpoints…</span>{/if}
			</div>
			{#if note}
				<Notice tone="warning" text={note} />
			{/if}
			{#if rows.length}
				<ol class="flex flex-col gap-2">
					{#each rows as row (row.id)}
						<li
							{@attach pickOn(row.id)}
							class="flex cursor-pointer flex-col gap-3 rounded-lg border p-3 sm:flex-row {picked === row.id ? 'border-fg bg-surface-2' : 'border-line bg-surface-1 hover:border-line-hover'}"
						>
							<div class="lt-row-head flex min-w-0 flex-col gap-2">
								<button type="button" class="flex flex-col gap-1 text-left" aria-pressed={picked === row.id}>
									<span class="font-medium text-fg">{row.label}</span>
									<span class="flex flex-wrap gap-x-1.5 text-xs">
										{#each row.detail as badge, index (index)}
											{#if index}<span class="text-fg-subtle" aria-hidden="true">·</span>{/if}
											<span class={TONES[badge.tone]}>{badge.text}</span>
										{/each}
									</span>
									<span class="flex items-center gap-2">
										<span class="relative h-1.5 w-24 rounded bg-surface-3" aria-hidden="true">
											{#if row.bar}
												<span class="absolute inset-y-0 left-0 rounded {row.best ? 'bg-success' : 'bg-fg-subtle'}" style="width: {row.bar.fill}%"></span>
												{#if row.bar.band}
													<span class="absolute -top-1 h-3.5 rounded-sm bg-fg/20" style="left: {row.bar.band.left}%; width: {row.bar.band.width}%"></span>
												{/if}
											{/if}
										</span>
										<span class="font-mono text-sm {row.score ? (row.best ? 'text-success' : 'text-fg') : 'text-fg-subtle'}">{row.score || NO_SCORE}</span>
										<span class="font-mono text-xs text-fg-muted">{row.margin}</span>
									</span>
								</button>
								{#if row.draw || row.refine || (actions.export && row.mergeable)}
									<span class="flex flex-wrap items-center gap-2">
										{#if row.draw}
											<ActionButton disabled={busy || scoring || !row.ready} onclick={() => render(drawSamples, row.id)}>Draw samples</ActionButton>
										{/if}
										{#if row.refine}
											<button type="button" class={SMALL_BUTTON} disabled={busy || scoring || !row.ready} onclick={() => render(refineScore, row.id)}>Refine +8</button>
										{/if}
										{#if actions.export && row.mergeable}
											<label class="flex cursor-pointer items-center gap-1.5 text-xs text-fg-muted">
												<input type="checkbox" value={row.id} bind:group={ticked} />
												merge
											</label>
										{/if}
									</span>
								{/if}
								{#if row.render.live}
									<div class="flex flex-col gap-1.5">
										<span class="text-sm text-fg">{row.render.text}</span>
										{#if row.render.progress !== null}
											<span
												class="h-1.5 overflow-hidden rounded bg-surface-3"
												role="progressbar"
												aria-label={row.render.text}
												aria-valuemin="0"
												aria-valuemax="100"
												aria-valuenow={row.render.progress}
											>
												<span class="block h-full bg-fg" style="width: {row.render.progress}%"></span>
											</span>
										{/if}
										<span class="text-xs text-fg-muted">A generation started on the graphics card stops the drawing.</span>
									</div>
								{:else if row.render.failed}
									<p class="text-sm text-danger">{row.render.text}</p>
								{/if}
							</div>
							<div class="flex min-w-0 flex-1 flex-col">
								{#if row.samples.length}
									<ul class="lt-samples flex flex-wrap gap-1.5">
										{#each row.samples as cell, index (index)}
											<SampleImage name={cell.name} {samples} caption={cell.caption} />
										{/each}
									</ul>
								{:else}
									<p class="rounded-md border border-dashed border-line-strong p-4 text-sm text-fg-muted">{row.empty}</p>
								{/if}
							</div>
						</li>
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
			<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
				<h2 class="text-md font-semibold text-fg">Exported</h2>
				{#each exportNotes(data) as line (line)}
					<p class="text-sm text-fg">{line}</p>
				{/each}
			</section>
		{/if}

		{#if actions.export}
			<ExtendPanel {api} run={data} onQueued={onRun} />
		{/if}

		<SlowImages {api} {runId} step={data.step} {onOpenDataset} />

	{/if}
</section>
