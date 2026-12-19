<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import LikenessCurve from './LikenessCurve.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import SlowImages from './SlowImages.svelte';
	import SampleImage from './SampleImage.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { computeScores, drawSamples, exportRun, getResult, getSample, mergeCheckpoints, refineScore, startLoadTest } from '../lib/client.js';
	import { toast } from '../lib/host.js';
	import { createSampleImages } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import {
		LOAD_TEST_POLL_MS,
		NO_SCORE,
		checkpointPanel,
		exportNotes,
		exportReady,
		exportTitle,
		loadTestState,
		mergeLabel,
		mergeReady,
		nameHint,
		renderFinished,
		renderState,
		resultGrid,
		scoreNote
	} from '../lib/result.js';
	import { resultActions, runSummary } from '../lib/runs.js';

	let { api, runId, onBack, onRun, onOpenDataset } = $props();

	const TONES = { success: 'text-success', accent: 'text-accent', muted: 'text-fg-muted', subtle: 'text-fg-subtle' };
	const HEADING = 'text-xs uppercase tracking-wide text-fg-subtle';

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
	const grid = $derived(data ? resultGrid(data) : null);
	const panel = $derived(data ? checkpointPanel(data, chosen) : null);
	const steps = $derived(grid ? grid.rows.filter((row) => row.mergeable) : []);
	const test = $derived(loadTestState(data?.load_test));
	const hint = $derived(nameHint(name));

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

	async function exportChoice() {
		busy = true;
		refusal = '';
		const result = await exportRun(api, runId, chosen, name);
		busy = false;
		if (!result.ok) {
			refusal = result.error.message;
			return;
		}
		data = { ...data, ...result.data };
		chosen = null;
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

	async function render(send) {
		busy = true;
		const result = await send(api, runId, panel.id);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = result.data;
		poller.poll();
	}

	async function tryLoRA() {
		busy = true;
		const result = await startLoadTest(api, runId);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = { ...data, load_test: result.data };
		poller.poll();
	}
</script>

<section class="flex flex-col gap-6">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>All datasets and runs</ActionButton>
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

		<section class="flex flex-col gap-3">
			<div class="flex flex-wrap items-center gap-2">
				<h2 class="mr-auto {HEADING}">1 · Compare the checkpoints</h2>
				{#if scoring}<span class="text-xs text-fg-muted">Scoring the checkpoints…</span>{/if}
			</div>
			{#if note}
				<Notice tone="warning" text={note} />
			{/if}
			<LikenessCurve {data} />
			{#if grid.rows.length}
				<div class="flex flex-wrap gap-6">
					<fieldset class="flex min-w-0 flex-[1_1_460px] flex-col gap-1.5">
						<legend class="sr-only">Checkpoint</legend>
						{#each grid.rows as row (row.id)}
							<label
								class="flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 {chosen === row.id ? 'border-fg bg-surface-2' : 'border-line hover:border-line-hover'}"
							>
								<input type="radio" name="result-checkpoint" value={row.id} bind:group={chosen} />
								<span class="flex min-w-0 flex-1 flex-col">
									<span class="font-medium text-fg">{row.label}</span>
									<span class="flex flex-wrap gap-x-1.5 text-xs">
										{#each row.detail as badge, index (index)}
											{#if index}<span class="text-fg-subtle" aria-hidden="true">·</span>{/if}
											<span class={TONES[badge.tone]}>{badge.text}</span>
										{/each}
									</span>
								</span>
								<span class="flex shrink-0 items-center gap-2">
									<span class="relative h-1.5 w-24 rounded bg-surface-3" aria-hidden="true">
										{#if row.bar}
											<span class="absolute inset-y-0 left-0 rounded {row.best ? 'bg-success' : 'bg-fg-subtle'}" style="width: {row.bar.fill}%"></span>
											{#if row.bar.band}
												<span class="absolute -top-1 h-3.5 rounded-sm bg-fg/20" style="left: {row.bar.band.left}%; width: {row.bar.band.width}%"></span>
											{/if}
										{/if}
									</span>
									<span class="w-16 text-right font-mono text-sm {row.score ? 'text-fg' : 'text-fg-subtle'}">{row.score || NO_SCORE}</span>
									<span class="w-14 text-right font-mono text-xs text-fg-muted">{row.margin}</span>
								</span>
							</label>
						{/each}
						<p class="text-xs text-fg-muted">
							Score = likeness of the samples to the faces of the dataset. The light band is its margin of error: two rows whose bands overlap cannot be told apart. Refine the
							score to narrow it.
						</p>
					</fieldset>

					<div class="flex min-w-0 flex-[1_1_400px] flex-col gap-3 self-start rounded-lg border border-line bg-surface-1 p-4">
						<div class="flex items-baseline gap-2">
							<h3 class="text-md font-semibold text-fg">{panel.title}</h3>
							<span class="text-xs text-fg-muted">{panel.count}</span>
						</div>
						{#if panel.cells.length}
							<ul class="grid grid-cols-4 gap-1.5">
								{#each panel.cells as cell, index (index)}
									<SampleImage name={cell.name} {samples} caption={cell.caption} />
								{/each}
							</ul>
						{:else}
							<p class="rounded-md border border-dashed border-line-strong p-4 text-sm text-fg-muted">{panel.empty}</p>
						{/if}
						{#if panel.render.live}
							<div class="flex flex-col gap-1.5">
								<span class="text-sm text-fg">{panel.render.text}</span>
								{#if panel.render.progress !== null}
									<span
										class="h-1.5 overflow-hidden rounded bg-surface-3"
										role="progressbar"
										aria-label={panel.render.text}
										aria-valuemin="0"
										aria-valuemax="100"
										aria-valuenow={panel.render.progress}
									>
										<span class="block h-full bg-fg" style="width: {panel.render.progress}%"></span>
									</span>
								{/if}
								<span class="text-xs text-fg-muted">A generation started on the graphics card stops the drawing.</span>
							</div>
						{:else if panel.render.failed}
							<p class="text-sm text-danger">{panel.render.text}</p>
						{/if}
						{#if panel.draw || panel.refine}
							<div class="flex flex-wrap items-center gap-2">
								{#if panel.draw}
									<ActionButton disabled={busy || scoring || !panel.ready} onclick={() => render(drawSamples)}>Draw samples</ActionButton>
								{/if}
								{#if panel.refine}
									<ActionButton disabled={busy || scoring || !panel.ready} onclick={() => render(refineScore)}>Refine the score · +8 images</ActionButton>
								{/if}
								<span class="text-xs text-fg-muted">Uses the graphics card. One at a time.</span>
							</div>
						{/if}
					</div>
				</div>
			{:else}
				<p class="text-sm text-fg-muted">This run saved no checkpoint, so there is nothing to export.</p>
			{/if}
		</section>

		{#if actions.export && steps.length}
			<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
				<div class="flex flex-wrap items-baseline gap-3">
					<h2 class={HEADING}>Optional · Merge steps</h2>
					<p class="text-xs text-fg-muted">Average two or more steps with equal weights. The merge appears in the list above, without samples: draw them to see and score it.</p>
				</div>
				<div class="flex flex-wrap items-center gap-2">
					{#each steps as row (row.id)}
						<label
							class="flex cursor-pointer items-center gap-1.5 rounded-full border px-3 py-1 text-sm {ticked.includes(row.id) ? 'border-fg text-fg' : 'border-line-strong text-fg-muted hover:border-line-hover'}"
						>
							<input type="checkbox" value={row.id} bind:group={ticked} />
							{row.label}
						</label>
					{/each}
					<ActionButton disabled={busy || !mergeReady(data, ticked)} onclick={merge}>{mergeLabel(data, ticked)}</ActionButton>
				</div>
			</section>
		{/if}

		{#if actions.export}
			<section class="flex flex-col gap-3 rounded-lg border border-line-strong bg-surface-1 p-4">
				<h2 class={HEADING}>2 · {exportTitle(data, chosen)}</h2>
				<p class="text-sm text-fg-muted">The checkpoint picked in the list above is the one exported.</p>
				<div class="flex flex-wrap items-end gap-3">
					<label class="{LABEL} w-80 max-w-full">
						Name
						<input class={FIELD} bind:value={name} autocomplete="off" spellcheck="false" />
					</label>
					<span class="flex-[1_1_240px] pb-2 {hint.error ? FIELD_ERROR : 'text-xs text-fg-subtle'}">{hint.text}</span>
					<ActionButton variant="primary" disabled={busy || scoring || !exportReady(data, chosen, name)} onclick={exportChoice}>Export</ActionButton>
				</div>
				{#if refusal}
					<Notice tone="danger" text={refusal} />
				{/if}
			</section>
		{/if}

		{#if actions.exported}
			<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
				<h2 class="text-md font-semibold text-fg">Exported</h2>
				{#each exportNotes(data) as line (line)}
					<p class="text-sm text-fg">{line}</p>
				{/each}
			</section>

			<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
				<div class="flex flex-wrap items-center gap-2">
					<h2 class="mr-auto text-md font-semibold text-fg">Test</h2>
					{#if test.action}
						<ActionButton disabled={busy} onclick={tryLoRA}>{test.action}</ActionButton>
					{/if}
				</div>
				{#if test.text}
					<p class="text-sm text-fg">{test.text}</p>
				{/if}
				<p class="text-xs text-fg-subtle">The test generation appears in the history of the app, not on this page. It tries the last exported file.</p>
			</section>
		{/if}

		<SlowImages {api} {runId} step={data.step} {onOpenDataset} />

		{#if actions.purge}
			<PurgePanel {api} run={data} />
		{/if}
	{/if}
</section>
