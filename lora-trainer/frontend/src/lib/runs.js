import { serverTime } from './format.js';
import { CACHING, CANCELLED, DONE, EXPORTING, FAILED, INTERRUPTED, LIVE, PREPARING, QUEUED, RUNNING, SELECTING, STOPPABLE, TRAINING, WITH_RESULT, YIELDED } from './runStates.js';
import { countOf, positive, textOf, whole } from './values.js';

export const RUN_POLL_MS = 2000;
const STOP = 'stop';
const CANCEL = 'cancel';
const CANCELLED_AT_ONCE = [QUEUED, YIELDED, INTERRUPTED, SELECTING];
const PURGED_FROM_RUN = [FAILED, CANCELLED];
const REQUEUED_BY = ['server', 'generation'];
const CHOOSE = 'Choose and export';
const OPEN_RESULT = 'Open the result';
const BACK_IN_QUEUE = 'The run goes back to its place in the queue by itself.';
const STATES = {
	[QUEUED]: 'Waiting in the queue',
	[PREPARING]: 'Preparing',
	[CACHING]: 'Preparing the images and captions',
	[TRAINING]: 'Training',
	[YIELDED]: 'Paused for a generation',
	[INTERRUPTED]: 'Interrupted',
	[SELECTING]: 'Training finished',
	[EXPORTING]: 'Exporting',
	[DONE]: 'Done',
	[FAILED]: 'Failed',
	[CANCELLED]: 'Cancelled'
};
const CAUSES = {
	user: 'You stopped the run. Resume it to continue from its last checkpoint.',
	engine: 'The training engine stopped answering.',
	server: `The server stopped during the run. ${BACK_IN_QUEUE}`,
	generation: `A generation needed the graphics card. ${BACK_IN_QUEUE}`,
	gpu: 'The graphics card did not have enough free memory to start the run.'
};
const INTENTS = { [STOP]: 'Stopping at the next step', [CANCEL]: 'Cancelling at the next step' };

function stepLine(run) {
	const step = `Step ${countOf(run.step)}`;
	const total = run.config?.training?.max_steps;
	return positive(total) ? `${step} of ${total}` : step;
}

function queueLine(position) {
	if (!whole(position)) return '';
	return position === 0 ? 'Next in the queue' : `Position ${position + 1} in the queue`;
}

function waitOf(run, state) {
	if (state !== QUEUED) return null;
	const at = serverTime(run.start_after);
	const idleMinutes = countOf(run.idle_minutes);
	return at || idleMinutes ? { at, idleMinutes } : null;
}

export function waitText(wait, formatTime) {
	if (!wait) return '';
	const parts = [];
	if (wait.at) parts.push(`after ${formatTime(wait.at)}`);
	if (wait.idleMinutes) parts.push(`once the graphics card has been free for ${wait.idleMinutes} min`);
	return `Starts ${parts.join(', ')}`;
}

export function runSummary(run) {
	const state = textOf(run.state);
	return {
		state: STATES[state] ?? state,
		dataset: textOf(run.dataset?.name),
		step: stepLine(run),
		queue: queueLine(run.queue_position),
		wait: waitOf(run, state),
		cause: state === INTERRUPTED ? (CAUSES[run.interrupted_by] ?? '') : '',
		error: textOf(run.error_message),
		intent: INTENTS[run.intent] ?? '',
		yielded: state === YIELDED,
		created: serverTime(run.created_at),
		started: serverTime(run.started_at),
		finished: serverTime(run.finished_at)
	};
}

export function isLive(run) {
	if (run?.state === INTERRUPTED) return REQUEUED_BY.includes(run.interrupted_by);
	return LIVE.includes(run?.state);
}

export function isStopped(run) {
	return run?.state === INTERRUPTED && !isLive(run);
}

export function toExport(run) {
	return run?.state === SELECTING;
}

export function isEngaged(run) {
	return RUNNING.includes(run?.state);
}

export function stepShare(run) {
	const total = run?.config?.training?.max_steps;
	return positive(total) && Number.isInteger(run.step) ? Math.min(1, Math.max(0, run.step / total)) : 0;
}

export function runActions(run) {
	const state = run?.state;
	const running = RUNNING.includes(state);
	return {
		stop: STOPPABLE.includes(state) && !run.intent,
		cancel: CANCELLED_AT_ONCE.includes(state) || (running && run.intent !== CANCEL),
		resume: state === INTERRUPTED,
		finish: isStopped(run) && Boolean(run.checkpoints?.length),
		result: hasResult(run),
		purge: PURGED_FROM_RUN.includes(state)
	};
}

export function cancelMessage(run) {
	return run?.finished_step && run.state !== SELECTING
		? 'Cancel the added steps? The checkpoints of this run stay, and you can still choose and export one.'
		: 'Cancel this run? A cancelled run cannot be resumed.';
}

export function hasResult(run) {
	return WITH_RESULT.includes(run?.state);
}

export function resultLabel(run) {
	return run.state === SELECTING ? CHOOSE : OPEN_RESULT;
}

export function resultActions(run) {
	const done = run.state === DONE;
	return { export: run.state === SELECTING || done, exported: done, loadTest: done, purge: done };
}
