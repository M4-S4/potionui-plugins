<script>
	import { onDestroy, onMount } from 'svelte';
	import LoadFailure from './LoadFailure.svelte';
	import { createClock } from './clock.svelte.js';
	import { pollEvery } from '../lib/browser.js';
	import { getRunEvents, listRuns } from '../lib/client.js';
	import { emptyFeed, readEvents } from '../lib/events.js';
	import { RUN_POLL_MS, isEngaged, isLive, runSummary, stepShare, waitText } from '../lib/runs.js';
	import { runStages, timeLeftText } from '../lib/stages.js';
	import { runsOf } from '../lib/tabs.js';
	import { openRun } from '../lib/view.js';

	let { api, datasetId = null, runs = $bindable(), onOpen } = $props();

	const SECOND = 1000;
	const clock = createClock(SECOND);
	let feeds = $state.raw({});
	let loadError = $state('');
	const poller = pollEvery(RUN_POLL_MS, follow);
	const live = $derived((datasetId ? runsOf(runs, datasetId) : runs).filter(isLive));

	onMount(poller.poll);
	onDestroy(poller.close);

	async function follow() {
		const result = await listRuns(api);
		if (poller.closed()) return false;
		loadError = result.ok ? '' : result.error.message;
		if (!result.ok) return live.length > 0;
		const listed = result.data ?? [];
		const engaged = listed.filter(isEngaged);
		const read = await Promise.all(engaged.map(({ id }) => readEvents((offset) => getRunEvents(api, id, offset), feeds[id] ?? emptyFeed())));
		if (poller.closed()) return false;
		feeds = Object.fromEntries(engaged.map(({ id }, index) => [id, read[index].feed]));
		runs = listed;
		return live.length > 0;
	}

	const shown = $derived(
		[...live]
			.sort((left, right) => Number(isEngaged(right)) - Number(isEngaged(left)) || (left.queue_position ?? 0) - (right.queue_position ?? 0))
			.map((run) => ({
				run,
				summary: runSummary(run),
				percent: Math.round(stepShare(run) * 100),
				left: feeds[run.id] ? timeLeftText(runStages(feeds[run.id].session, run.config, clock.now / SECOND, true)) : ''
			}))
	);
</script>

{#if loadError}
	<LoadFailure text={loadError} onRetry={poller.poll} />
{/if}
{#if shown.length}
	<section class="flex flex-col gap-3">
		<h2 class="text-lg font-semibold text-fg">In progress</h2>
		<ul class="flex flex-col gap-3">
			{#each shown as { run, summary, percent, left } (run.id)}
				<li>
					<button type="button" class="flex w-full flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4 text-left hover:border-line-hover" onclick={() => onOpen(openRun(run))}>
						<span class="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1">
							<span class="font-medium text-fg">{summary.dataset || 'A removed dataset'}</span>
							<span class="text-sm text-fg-muted">{summary.intent || summary.state}</span>
							<span class="ml-auto text-sm text-fg">{summary.queue || summary.step}</span>
						</span>
						{#if percent || isEngaged(run)}
							<span class="h-2 w-full overflow-hidden rounded-full bg-surface-3" aria-hidden="true">
								<span class="block h-full rounded-full bg-accent" style="width: {percent}%"></span>
							</span>
						{/if}
						{#if left}<span class="text-sm text-fg-muted">{left}</span>{/if}
						{#if summary.wait}<span class="text-sm text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</span>{/if}
						{#if summary.cause}<span class="text-sm text-warning">{summary.cause}</span>{/if}
					</button>
				</li>
			{/each}
		</ul>
	</section>
{/if}
