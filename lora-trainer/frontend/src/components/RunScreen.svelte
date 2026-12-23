<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import LossCurve from './LossCurve.svelte';
	import Notice from './Notice.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import SampleImage from './SampleImage.svelte';
	import SlowImages from './SlowImages.svelte';
	import StageList from './StageList.svelte';
	import SteerPanel from './SteerPanel.svelte';
	import { cancelRun, finishRun, getRun, getRunEvents, getSample, getSocketTicket, resumeRun, stopRun } from '../lib/client.js';
	import { emptyFeed, progressFigures, readEvents, sampleGroups } from '../lib/events.js';
	import { eventTime, sampleProfileNote } from '../lib/format.js';
	import { confirm, toast } from '../lib/host.js';
	import { createSampleImages } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import { originNote } from '../lib/startFrom.js';
	import { RUN_POLL_MS, cancelMessage, isLive, resultLabel, runActions, runSummary, waitText } from '../lib/runs.js';
	import { openRunSignal } from '../lib/socket.js';
	import { runStages } from '../lib/stages.js';
	import { resumeBody, settingsForm } from '../lib/steer.js';

	let { api, runId, onBack, onResult, onOpenDataset, onResults } = $props();

	const TONES = { warning: 'text-warning', danger: 'text-danger' };
	const SECOND = 1000;

	let run = $state.raw(null);
	let feed = $state.raw(emptyFeed());
	let loadError = $state('');
	let pollError = $state('');
	let busy = $state(false);
	let settings = $state(null);
	let now = $state(Date.now() / SECOND);
	let closeSignal = () => {};

	const samples = createSampleImages((name) => getSample(api, runId, name), {
		create: (blob) => URL.createObjectURL(blob),
		revoke: (url) => URL.revokeObjectURL(url)
	});
	const poller = createPoller(step, { set: (callback, delay) => setTimeout(callback, delay), clear: (id) => clearTimeout(id) }, RUN_POLL_MS);
	const host = () => window.__potionui;
	const summary = $derived(run ? runSummary(run) : null);
	const actions = $derived(runActions(run));
	const figures = $derived(progressFigures(feed.progress, isLive(run)));
	const groups = $derived(sampleGroups(feed.samples));
	const stages = $derived(runStages(feed.session, run?.config, now, isLive(run)));
	const clock = setInterval(() => (now = Date.now() / SECOND), SECOND);

	onMount(() => {
		poller.poll();
		closeSignal = openRunSignal({
			getTicket: () => getSocketTicket(api),
			location: window.location,
			createSocket: (url) => new WebSocket(url),
			runId,
			onSignal: poller.poll
		});
	});

	onDestroy(() => {
		poller.close();
		clearInterval(clock);
		closeSignal();
		samples.release();
	});

	async function step() {
		const [found, read] = await Promise.all([getRun(api, runId), readEvents((offset) => getRunEvents(api, runId, offset), feed)]);
		if (poller.closed()) return false;
		feed = read.feed;
		if (found.ok) run = found.data;
		if (found.ok && settings === null) settings = settingsForm(found.data);
		loadError = run ? '' : found.error.message;
		pollError = (found.ok ? read.error : found.error)?.message ?? '';
		return isLive(run);
	}

	async function act(call, body) {
		busy = true;
		const result = await call(api, runId, body);
		busy = false;
		if (!result.ok) {
			toast(host(), 'error', result.error.message);
			return false;
		}
		run = { ...result.data, checkpoints: run.checkpoints };
		poller.poll();
		return true;
	}

	async function finish() {
		const sure = await confirm(host(), {
			title: 'Finish here',
			message: 'End the training at its last checkpoint? You then choose among the checkpoints it has, and the run cannot be resumed.',
			confirmLabel: 'Finish here'
		});
		if (sure && (await act(finishRun))) onResult();
	}

	async function cancel() {
		const sure = await confirm(host(), {
			title: 'Cancel run',
			message: cancelMessage(run),
			variant: 'danger',
			confirmLabel: 'Cancel run'
		});
		if (sure) act(cancelRun);
	}
</script>

<section class="flex flex-col gap-4">
	<div class="flex flex-wrap items-center gap-3">
		<ActionButton onclick={onBack}>All datasets</ActionButton>
		{#if run?.dataset_id}<ActionButton onclick={() => onResults(run.dataset_id)}>Back to the dataset</ActionButton>{/if}
		{#if summary}
			<div class="flex min-w-0 flex-1 flex-col">
				<h1 class="truncate text-lg font-semibold text-fg">{summary.state}</h1>
				<p class="text-xs text-fg-muted">
					{summary.step}{summary.queue ? ` · ${summary.queue}` : ''}{summary.intent ? ` · ${summary.intent}` : ''}
				</p>
				{#if summary.wait}
					<p class="text-xs text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</p>
				{/if}
				<p class="text-xs text-fg-subtle">
					{#if summary.started}Started {summary.started.toLocaleString()}{/if}{#if summary.finished}{summary.started ? ' · ' : ''}Finished {summary.finished.toLocaleString()}{/if}
				</p>
			</div>
			{#if actions.stop}<ActionButton disabled={busy} onclick={() => act(stopRun)}>Stop</ActionButton>{/if}
			{#if actions.resume}<ActionButton variant="primary" disabled={busy} onclick={() => act(resumeRun, resumeBody(settings))}>Resume</ActionButton>{/if}
			{#if actions.finish}<ActionButton disabled={busy} onclick={finish}>Finish here</ActionButton>{/if}
			{#if actions.cancel}<ActionButton variant="danger" disabled={busy} onclick={cancel}>Cancel</ActionButton>{/if}
			{#if actions.result}<ActionButton variant="primary" onclick={onResult}>{resultLabel(run)}</ActionButton>{/if}
		{/if}
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={poller.poll} />
	{:else if summary}
		{#if summary.yielded}
			<Notice tone="warning" text="The graphics card was handed to a generation. The run resumes by itself." />
		{/if}
		{#if summary.cause}
			<Notice tone="warning" text={summary.cause} />
		{/if}
		{#if summary.error}
			<Notice tone="danger" text={summary.error} />
		{/if}
		{#if pollError}
			<LoadFailure text={pollError} onRetry={poller.poll} />
		{/if}

		<SteerPanel {api} {run} bind:settings resumable={actions.resume} onChanged={(changed) => (run = changed)} />

		{#if stages.stages.length}
			<StageList plan={stages} />
		{/if}
		{#if originNote(run?.config)}
			<p class="text-xs text-fg-muted">{originNote(run.config)}</p>
		{/if}
		{#if sampleProfileNote(run?.config?.samples)}
			<p class="text-xs text-fg-muted">{sampleProfileNote(run.config.samples)}</p>
		{/if}

		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<h2 class="text-md font-semibold text-fg">Progress</h2>
			{#if figures.length}
				<dl class="grid grid-cols-2 gap-3 sm:grid-cols-5">
					{#each figures as figure (figure.label)}
						<div class="flex flex-col">
							<dt class="text-xs text-fg-muted">{figure.label}</dt>
							<dd class="font-mono text-sm text-fg">{figure.value}</dd>
						</div>
					{/each}
				</dl>
			{/if}
			<LossCurve points={feed.points} />
		</section>

		<SlowImages {api} {runId} step={run.step} {onOpenDataset} />

		<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
			<h2 class="text-md font-semibold text-fg">Samples</h2>
			{#each groups as group (group.step)}
				<div class="flex flex-col gap-2">
					<h3 class="text-sm font-medium text-fg">Step {group.step}</h3>
					<ul class="grid grid-cols-2 gap-2 sm:grid-cols-4">
						{#each group.names as name (name)}
							<SampleImage {name} {samples} />
						{/each}
						{#each group.free as entry (entry.name)}
							<SampleImage name={entry.name} {samples} caption={entry.prompt} />
						{/each}
					</ul>
				</div>
			{:else}
				<p class="text-sm text-fg-muted">No sample yet. Samples are drawn while the run trains.</p>
			{/each}
		</section>

		<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
			<h2 class="text-md font-semibold text-fg">Journal</h2>
			{#if feed.journal.length}
				<ol class="flex flex-col gap-1 text-sm">
					{#each feed.journal as entry, index (index)}
						<li class="flex gap-3">
							<span class="shrink-0 font-mono text-xs text-fg-subtle">{eventTime(entry.ts)?.toLocaleTimeString() ?? ''}</span>
							<span class={TONES[entry.tone] ?? 'text-fg'}>{entry.text}</span>
						</li>
					{/each}
				</ol>
			{:else}
				<p class="text-sm text-fg-muted">Nothing in the journal yet.</p>
			{/if}
		</section>

		{#if actions.purge}
			<PurgePanel {api} {run} />
		{/if}
	{/if}
</section>
