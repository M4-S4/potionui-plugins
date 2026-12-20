export const POLL_MS = 1500;
const IDLE = 'idle';
const RUNNING = 'running';
const DONE = 'done';
const FAILED = 'failed';
const CANCELLED = 'cancelled';
const RESUMABLE = [CANCELLED, FAILED];
const NO_WRITER = 'Captions cannot be written automatically on this server';
const NOTHING_TO_CAPTION = 'Every active image already has a caption';
const STOPPED = 'Captioning stopped on an error';

function count(value) {
	return Number.isInteger(value) && value > 0 ? value : 0;
}

function text(value) {
	return typeof value === 'string' ? value : '';
}

export function readJob(data) {
	return {
		state: text(data?.state) || IDLE,
		total: count(data?.total),
		done: count(data?.done),
		failed: count(data?.failed),
		error: text(data?.error?.message),
		template: text(data?.template)
	};
}

export function nextJob(previous, data) {
	const next = readJob(data);
	return { ...next, template: next.template || previous.template };
}

export function readWriter(data) {
	if (data?.available === true) return { available: true, message: text(data.message) };
	return { available: false, message: text(data?.message) || NO_WRITER };
}

const processed = (job) => job.done + job.failed;

export function jobPercent(job) {
	return job.total ? Math.round((processed(job) * 100) / job.total) : 0;
}

export function isRunning(job) {
	return job.state === RUNNING;
}

export function isFailed(job) {
	return job.state === FAILED;
}

export function canResume(job, uncaptioned) {
	return RESUMABLE.includes(job.state) && uncaptioned > 0;
}

export function startBlocker(writer, uncaptioned) {
	if (!writer.available) return writer.message;
	return uncaptioned > 0 ? '' : NOTHING_TO_CAPTION;
}

function failedNote(job) {
	return job.failed ? `, ${job.failed} could not be captioned` : '';
}

const LINES = {
	[RUNNING]: (job) => `Writing captions: ${processed(job)} of ${job.total} images${failedNote(job)}`,
	[DONE]: (job) => `Captions written: ${job.done} of ${job.total} images${failedNote(job)}`,
	[CANCELLED]: (job) => `Captioning cancelled after ${processed(job)} of ${job.total} images`,
	[FAILED]: (job) => job.error || STOPPED
};

export function jobLine(job) {
	return LINES[job.state]?.(job) ?? '';
}
