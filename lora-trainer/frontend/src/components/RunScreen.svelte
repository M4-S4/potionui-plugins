<script>
	import { onDestroy, onMount } from 'svelte';
	import LoadFailure from './LoadFailure.svelte';
	import LossCurve from './LossCurve.svelte';
	import Notice from './Notice.svelte';
	import Panel from './Panel.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import RunHeader from './RunHeader.svelte';
	import RunJournal from './RunJournal.svelte';
	import RunSamples from './RunSamples.svelte';
	import SlowImages from './SlowImages.svelte';
	import StageList from './StageList.svelte';
	import SteerPanel from './SteerPanel.svelte';
	import { createClock } from './clock.svelte.js';
	import { ask, fail, pollEvery, sampleImages } from '../lib/browser.js';
	import { cancelRun, finishRun, getRun, getRunEvents, getSample, getSocketTicket, resumeRun, stopRun } from '../lib/client.js';
	import { emptyFeed, progressFigures, readEvents } from '../lib/events.js';
	import { sampleProfileNote } from '../lib/format.js';
	import { RUN_POLL_MS, cancelMessage, isLive, runActions, runSummary } from '../lib/runs.js';
	import { openRunSignal } from '../lib/socket.js';
	import { runStages } from '../lib/stages.js';
	import { originNote } from '../lib/startFrom.js';
	import { resumeBody, settingsForm } from '../lib/steer.js';

	let { api, runId, onBack, onResult, onOpenDataset, onResults } = $props();

	const SECOND = 1000;

	let run = $state.raw(null);
	let feed = $state.raw(emptyFeed());
	let loadError = $state('');
	let pollError = $state('');
	let busy = $state(false);
	let settings = $state(null);
	let closeSignal = () => {};

	const samples = sampleImages((name) => getSample(api, runId, name));
	const poller = pollEvery(RUN_POLL_MS, step);
	const clock = createClock(SECOND);
	const live = $derived(isLive(run));
	const summary = $derived(run && runSummary(run));
	const actions = $derived(runActions(run));
	const figures = $derived(progressFigures(feed.progress, live));
	const stages = $derived(runStages(feed.session, run?.config, clock.now / SECOND, live));
	const notes = $derived([originNote(run?.config), sampleProfileNote(run?.config?.samples)].filter(Boolean));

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
			fail(result.error);
			return false;
		}
		run = { ...result.data, checkpoints: run.checkpoints };
		poller.poll();
		return true;
	}

	async function finish() {
		const sure = await ask({
			title: 'Finish here',
			message: 'End the training at its last checkpoint? You then choose among the checkpoints it has, and the run cannot be resumed.',
			confirmLabel: 'Finish here'
		});
		if (sure && (await act(finishRun))) onResult();
	}

	async function cancel() {
		const sure = await ask({ title: 'Cancel run', message: cancelMessage(run), variant: 'danger', confirmLabel: 'Cancel run' });
		if (sure) act(cancelRun);
	}
</script>

<section class="flex flex-col gap-4">
	<RunHeader
		{run}
		{summary}
		{actions}
		{busy}
		{onBack}
		{onResults}
		{onResult}
		onStop={() => act(stopRun)}
		onResume={() => act(resumeRun, resumeBody(settings))}
		onFinish={finish}
		onCancel={cancel}
	/>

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
		{#each notes as note (note)}
			<p class="text-xs text-fg-muted">{note}</p>
		{/each}

		<Panel title="Progress">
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
		</Panel>

		<SlowImages {api} {runId} step={run.step} {onOpenDataset} />

		<RunSamples drawn={feed.samples} {samples} />

		<RunJournal journal={feed.journal} />

		{#if actions.purge}
			<PurgePanel {api} {run} />
		{/if}
	{/if}
</section>
