import { formatBytes } from './format.js';
import { filled } from './values.js';

const NOTHING_TO_PURGE = 'Nothing is left to clean up.';
const NOTHING_CACHED = 'The cache is empty.';
const CLEAR = 'Clear cache';
const GOES = 'the optimizer states and the caches';
const STAYS = 'the samples and the journal';

function estimateOf(data, told, nothing) {
	const size = formatBytes(data?.bytes);
	const ready = size !== '' && data.bytes > 0;
	return { size, text: ready ? told(size) : nothing, ready };
}

export function purgeEstimate(data) {
	return estimateOf(data, (size) => `Cleaning up frees ${size}.`, NOTHING_TO_PURGE);
}

export function cacheEstimate(data) {
	return estimateOf(data, (size) => `Encoded captions and prepared images kept for every run: ${size}.`, NOTHING_CACHED);
}

export function purgeConfirm(run, size) {
	const message = filled(run.chosen_checkpoint_id)
		? `Goes: the checkpoints that were not exported last, ${GOES}. Stays: the exported LoRA, ${STAYS}.`
		: `Goes: the checkpoints, ${GOES}. Stays: ${STAYS}.`;
	return { title: 'Clean up run', message: `Free ${size}? ${message}`, variant: 'danger', confirmLabel: 'Clean up' };
}

export function cacheConfirm(size) {
	return {
		title: CLEAR,
		message: `Free ${size}? The next runs encode their captions and prepare their images again. Runs and models stay.`,
		variant: 'danger',
		confirmLabel: CLEAR
	};
}

export function freedNote(data) {
	return `Freed ${formatBytes(data.bytes)}.`;
}
