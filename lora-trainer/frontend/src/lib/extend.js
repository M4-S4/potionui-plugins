import { formatDuration } from './format.js';

export const DEFAULT_ADDED = 300;

function whole(value) {
	return Number.isInteger(value) && value > 0;
}

export function extensionView(extension, added) {
	if (!extension) return null;
	if (extension.refusal) return { refusal: extension.refusal, error: '', note: '', ready: false };
	if (!whole(added) || added > extension.max_added) {
		return { refusal: '', error: `Give a whole number from 1 to ${extension.max_added}`, note: '', ready: false };
	}
	const total = `Goes on from step ${extension.step} to step ${extension.step + added}`;
	const seconds = extension.seconds_per_step;
	const time = Number.isFinite(seconds) && seconds > 0 ? `, about ${formatDuration(seconds * added)} of training at the speed of this run, before its samples` : '';
	return { refusal: '', error: '', note: `${total}${time}.`, ready: true };
}

export function addedStepsFailed(run) {
	return run?.finished_step && run.error_message ? `The added steps did not finish: ${run.error_message} The checkpoints made before are still here.` : '';
}
