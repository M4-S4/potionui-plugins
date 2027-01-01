<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import Bar from './Bar.svelte';
	import BarFact from './BarFact.svelte';
	import Facts from './Facts.svelte';
	import LearningGrid from './LearningGrid.svelte';
	import LikenessCurve from './LikenessCurve.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import LossCurve from './LossCurve.svelte';
	import Notice from './Notice.svelte';
	import Pane from './Pane.svelte';
	import Panel from './Panel.svelte';
	import Portrait from './Portrait.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import RunJournal from './RunJournal.svelte';
	import RunSamples from './RunSamples.svelte';
	import SampleViewer from './SampleViewer.svelte';
	import Screen from './Screen.svelte';
	import SlowImages from './SlowImages.svelte';
	import Stage from './Stage.svelte';
	import StageList from './StageList.svelte';
	import SteerPanel from './SteerPanel.svelte';
	import { createClock } from './clock.svelte.js';
	import { ask, fail, pollEvery, sampleImages } from '../lib/browser.js';
	import { cancelRun, finishRun, getLive, getRun, getRunEvents, getSample, getSocketTicket, resumeRun, stopRun } from '../lib/client.js';
	import { emptyFeed, progressFigures, readEvents } from '../lib/events.js';
	import { sampleProfileNote } from '../lib/format.js';
	import { portraitSteps, promptChoices, readLive } from '../lib/portrait.js';
	import { runFacts } from '../lib/runFacts.js';
	import { RUN_POLL_MS, cancelMessage, isLive, resultLabel, runActions, runSummary, stepShare, waitText } from '../lib/runs.js';
	import { openRunSignal } from '../lib/socket.js';
	import { runStages, shortTimeLeft } from '../lib/stages.js';
	import { originNote } from '../lib/startFrom.js';
	import { resumeBody, settingsForm } from '../lib/steer.js';
	import { NEW_RUN } from '../lib/view.js';
	import { runRounds } from '../lib/viewer.js';

	let { api, runId, name = 'Training', thumbnails, onResult, onOpenDataset, onAnother = undefined, onChanged } = $props();

	const SECOND = 1000;
	const PEAK = 'Peak memory';

	let run = $state.raw(null);
	let feed = $state.raw(emptyFeed());
	let found = $state.raw(readLive(null));
	let loadError = $state('');
	let pollError = $state('');
	let busy = $state(false);
	let settings = $state(null);
	let sample = $state(0);
	let enlarged = $state(null);
	let closeSignal = () => {};

	const samples = sampleImages((name) => getSample(api, runId, name));
	const poller = pollEvery(RUN_POLL_MS, step);
	const clock = createClock(SECOND);
	const live = $derived(isLive(run));
	const summary = $derived(run && runSummary(run));
	const actions = $derived(runActions(run));
	const figures = $derived(progressFigures(feed.progress, live));
	const peak = $derived(figures.find(({ label }) => label === PEAK)?.value ?? '');
	const stages = $derived(runStages(feed.session, run?.config, clock.now / SECOND, live));
	const left = $derived(shortTimeLeft(stages));
	const steps = $derived(portraitSteps(feed.samples, run?.config, sample, live));
	const latest = $derived(steps.findLast(({ name }) => name)?.name ?? null);
	const percent = $derived(Math.round(stepShare(run) * 100));
	const notes = $derived([originNote(run?.config), sampleProfileNote(run?.config?.samples)].filter(Boolean));
	const status = $derived(summary && ([summary.step, summary.queue, summary.intent].filter(Boolean).join(' · ')));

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
		const [read, events, learned] = await Promise.all([getRun(api, runId), readEvents((offset) => getRunEvents(api, runId, offset), feed), getLive(api, runId)]);
		if (poller.closed()) return false;
		feed = events.feed;
		if (learned.ok) found = readLive(learned.data);
		if (read.ok) run = read.data;
		if (read.ok && settings === null) settings = settingsForm(read.data);
		loadError = run ? '' : read.error.message;
		pollError = (read.ok ? events.error : read.error)?.message ?? '';
		return isLive(run);
	}

	function keep(changed) {
		run = { ...run, ...changed, checkpoints: run.checkpoints };
		onChanged();
	}

	async function act(call, body) {
		busy = true;
		const result = await call(api, runId, body);
		busy = false;
		if (!result.ok) {
			fail(result.error);
			return false;
		}
		keep(result.data);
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

<Screen id={NEW_RUN}>
	<Pane label="Settings of the run">
		{#if onAnother}<div><ActionButton onclick={onAnother}>Set up another training</ActionButton></div>{/if}
		{#if run}
			<SteerPanel {api} {run} bind:settings resumable={actions.resume} onChanged={keep} />
			<Facts title="This run" facts={runFacts(run)} />
			{#each notes as note (note)}
				<p class="text-xs text-fg-muted">{note}</p>
			{/each}
			{#if stages.stages.length}<StageList plan={stages} />{/if}
			<RunJournal journal={feed.journal} />
			{#if actions.purge}<PurgePanel {api} {run} />{/if}
		{/if}
	</Pane>
	<Stage title={summary?.state ?? 'Training'} text={status ?? ''}>
		{#if loadError}
			<LoadFailure text={loadError} onRetry={poller.poll} />
		{:else if summary}
			{#if summary.wait}<p class="text-sm text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</p>{/if}
			{#if summary.yielded}<Notice tone="warning" text="The graphics card was handed to a generation. The run resumes by itself." />{/if}
			{#if summary.cause}<Notice tone="warning" text={summary.cause} />{/if}
			{#if summary.error}<Notice tone="danger" text={summary.error} />{/if}
			{#if pollError}<LoadFailure text={pollError} onRetry={poller.poll} />{/if}

			<div class="lt-portrait grid items-start gap-4">
				<Portrait {steps} {samples} {live} choices={promptChoices(run.config)} chosen={sample} onChoose={(id) => (sample = id)} onOpen={(name) => (enlarged = name)} />
				<div class="flex min-w-0 flex-col gap-4">
					<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4" aria-label="Progress">
						<p class="text-2xl font-semibold tabular-nums text-fg">{summary.step}</p>
						<div class="h-2 overflow-hidden rounded-full bg-surface-3" role="progressbar" aria-label="Steps done" aria-valuemin="0" aria-valuemax="100" aria-valuenow={percent}>
							<div class="lt-advance h-full rounded-full bg-signal" style="width: {percent}%"></div>
						</div>
					</section>
					<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4" aria-label="Likeness">
						<LikenessCurve {found} total={run.config?.training?.max_steps} {live} />
					</section>
					<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4" aria-label="Images learned">
						<LearningGrid {found} {thumbnails} {live} />
					</section>
				</div>
			</div>

			<Panel title="Loss">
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
			<RunSamples drawn={feed.samples} {samples} onOpen={(name) => (enlarged = name)} />
			<SlowImages {api} {runId} step={run.step} {onOpenDataset} />
		{/if}
	</Stage>
	<Bar images={samples} source={latest} over={name} title={summary?.state ?? 'Loading…'} text={status ?? ''}>
		{#snippet center()}
			{#if actions.stop}<ActionButton disabled={busy} onclick={() => act(stopRun)}>Stop</ActionButton>{/if}
			{#if actions.resume}<ActionButton variant="primary" disabled={busy} onclick={() => act(resumeRun, resumeBody(settings))}>Resume</ActionButton>{/if}
			{#if actions.finish}<ActionButton disabled={busy} onclick={finish}>Finish here</ActionButton>{/if}
			{#if actions.cancel}<ActionButton variant="danger" disabled={busy} onclick={cancel}>Cancel run</ActionButton>{/if}
			{#if actions.result}<ActionButton variant="primary" onclick={onResult}>{resultLabel(run)}</ActionButton>{/if}
		{/snippet}
		{#snippet side()}
			{#if live && left}<BarFact label="Time" value={left} />{/if}
			{#if peak}<BarFact label={PEAK} value={peak} />{/if}
		{/snippet}
	</Bar>
</Screen>

{#if enlarged}<SampleViewer rounds={runRounds(feed.samples, run?.config)} images={samples} bind:name={enlarged} />{/if}
