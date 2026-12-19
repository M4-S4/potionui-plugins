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
	import { computeScores, drawSamples, exportRun, getResult, getSample, mergeCheckpoints, startLoadTest } from '../lib/client.js';
	import { toast } from '../lib/host.js';
	import { createSampleImages } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import {
		LOAD_TEST_POLL_MS,
		drawReady,
		exportHeading,
		exportName,
		exportNotes,
		exportReady,
		loadTestState,
		mergeReady,
		renderFinished,
		renderState,
		resultGrid,
		scoreNote
	} from '../lib/result.js';
	import { resultActions, runSummary } from '../lib/runs.js';

	let { api, runId, onBack, onRun, onOpenDataset } = $props();

	let data = $state.raw(null);
	let loadError = $state('');
	let pollError = $state('');
	let note = $state('');
	let chosen = $state(null);
	let name = $state('');
	let refusal = $state('');
	let busy = $state(false);
	let scoring = $state(false);
	let picked = $state([]);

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
	const test = $derived(loadTestState(data?.load_test));
	const typed = $derived(exportName(name));
	const drawing = $derived(renderState(data?.render));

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
		const result = await mergeCheckpoints(api, runId, picked);
		busy = false;
		if (!result.ok) return fail(result.error);
		data = result.data;
		picked = [];
	}

	async function draw(checkpointId) {
		busy = true;
		const result = await drawSamples(api, runId, checkpointId);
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

<section class="flex flex-col gap-4">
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

		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<div class="flex flex-wrap items-center gap-2">
				<h2 class="mr-auto text-md font-semibold text-fg">Checkpoints</h2>
				{#if scoring}<span class="text-xs text-fg-muted">Scoring the checkpoints…</span>{/if}
			</div>
			{#if note}
				<Notice tone="warning" text={note} />
			{/if}
			<LikenessCurve {data} />
			{#if grid.rows.length}
				<div class="overflow-x-auto">
					<table class="w-full border-separate border-spacing-2 text-sm">
						<thead>
							<tr>
								<th scope="col" class="text-left text-xs font-medium text-fg-muted">Checkpoint</th>
								{#each grid.prompts as prompt, index (index)}
									<th scope="col" class="min-w-32 text-left text-xs font-medium text-fg-muted" title={prompt}>Prompt {index + 1}</th>
								{/each}
							</tr>
						</thead>
						<tbody>
							{#each grid.rows as row (row.id)}
								<tr>
									<th scope="row" class="w-40 text-left align-top font-normal">
										<label class="flex items-start gap-2">
											{#if actions.export && row.exportable}
												<input type="radio" class="mt-1" name="checkpoint" value={row.id} bind:group={chosen} />
											{/if}
											<span class="flex flex-col">
												{#if row.merged}
													<span class="font-medium text-fg">Merged</span>
													<span class="text-xs text-fg-muted">{row.merged}</span>
												{:else}
													<span class="font-medium text-fg">Step {row.step}</span>
												{/if}
												{#if row.score}<span class="font-mono text-xs text-fg-muted">Identity {row.score}</span>{/if}
												{#if row.best}<span class="text-xs font-medium text-success">Highest score</span>{/if}
												{#if row.chosen}<span class="text-xs font-medium text-accent">Exported</span>{/if}
												{#if !row.exportable}<span class="text-xs text-fg-subtle">Removed by the cleanup</span>{/if}
											</span>
										</label>
										{#if actions.export && row.mergeable}
											<label class="mt-1 flex items-center gap-2 text-xs text-fg-muted">
												<input type="checkbox" value={row.id} bind:group={picked} />
												Merge
											</label>
										{/if}
										{#if data.render?.checkpoint_id === row.id && drawing.text}
											<p class="mt-1 text-xs {drawing.failed ? 'text-danger' : 'text-fg-muted'}">{drawing.text}</p>
										{/if}
										{#if actions.export && row.drawable}
											<div class="mt-1">
												<ActionButton disabled={busy || !drawReady(data, row.id)} onclick={() => draw(row.id)}>Draw samples</ActionButton>
											</div>
										{/if}
									</th>
									{#each row.cells as cell, index (index)}
										<td class="align-top">
											{#if cell}
												<ul><SampleImage name={cell} {samples} /></ul>
											{/if}
										</td>
									{/each}
								</tr>
							{/each}
						</tbody>
					</table>
				</div>
				{#if actions.export && grid.rows.some((row) => row.mergeable)}
					<div class="flex flex-wrap items-center gap-3">
						<ActionButton disabled={busy || !mergeReady(data, picked)} onclick={merge}>Merge the selected checkpoints</ActionButton>
						<span class="text-xs text-fg-subtle">Tick two or more steps to average them with equal weights. Draw its samples to see and score the merged checkpoint.</span>
					</div>
				{/if}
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

		{#if actions.export}
			<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
				<h2 class="text-md font-semibold text-fg">{exportHeading(data)}</h2>
				<p class="text-sm text-fg-muted">Choose a checkpoint in the grid, then name the LoRA.</p>
				<label class="{LABEL} max-w-sm">
					Name
					<input class={FIELD} bind:value={name} disabled={!actions.export} autocomplete="off" spellcheck="false" />
					{#if name && typed.error}
						<span class={FIELD_ERROR}>{typed.error}</span>
					{:else if !typed.error}
						<span class="text-xs text-fg-subtle">The file name starts with {typed.name}.</span>
					{/if}
				</label>
				{#if refusal}
					<Notice tone="danger" text={refusal} />
				{/if}
				<div>
					<ActionButton variant="primary" disabled={busy || scoring || !exportReady(data, chosen, name)} onclick={exportChoice}>Export</ActionButton>
				</div>
			</section>
		{/if}

		<SlowImages {api} {runId} step={data.step} {onOpenDataset} />

		{#if actions.purge}
			<PurgePanel {api} run={data} />
		{/if}
	{/if}
</section>
