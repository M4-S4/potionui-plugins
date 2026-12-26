import { createClock } from './clock.svelte.js';
import { pollEvery } from '../lib/browser.js';
import { getRunEvents, listRuns } from '../lib/client.js';
import { emptyFeed, readEvents } from '../lib/events.js';
import { RUN_POLL_MS, isEngaged, isLive, runSummary, stepShare } from '../lib/runs.js';
import { runStages, timeLeftText } from '../lib/stages.js';

const SECOND = 1000;

export function createLiveRuns(api) {
	const clock = createClock(SECOND);
	const poller = pollEvery(RUN_POLL_MS, follow);
	let runs = $state.raw([]);
	let feeds = $state.raw({});
	let loaded = $state(false);
	let error = $state('');
	const live = $derived(runs.filter(isLive));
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

	async function follow() {
		const result = await listRuns(api);
		if (poller.closed()) return false;
		error = result.ok ? '' : result.error.message;
		if (!result.ok) return live.length > 0;
		const listed = result.data ?? [];
		const engaged = listed.filter(isEngaged);
		const read = await Promise.all(engaged.map(({ id }) => readEvents((offset) => getRunEvents(api, id, offset), feeds[id] ?? emptyFeed())));
		if (poller.closed()) return false;
		feeds = Object.fromEntries(engaged.map(({ id }, index) => [id, read[index].feed]));
		runs = listed;
		loaded = true;
		return live.length > 0;
	}

	return {
		poll: poller.poll,
		close: poller.close,
		get runs() { return runs; },
		get shown() { return shown; },
		get loaded() { return loaded; },
		get error() { return error; }
	};
}
