import { formatBytes } from './format.js';

const EMPTY = 'The cache is empty.';
const CLEAR = 'Clear cache';

export function cacheEstimate(data) {
	const size = formatBytes(data?.bytes);
	const ready = size !== '' && data.bytes > 0;
	return { size, text: ready ? `Encoded captions and prepared images kept for every run: ${size}.` : EMPTY, ready };
}

export function cacheConfirm(size) {
	return {
		title: CLEAR,
		message: `Free ${size}? The next runs encode their captions and prepare their images again. Runs and models stay.`,
		variant: 'danger',
		confirmLabel: CLEAR
	};
}
