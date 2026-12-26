import { list } from './values.js';

export const SLOW_RATIO = 1.2;
export const MIN_SAMPLES = 3;
const BAND_NAMES = ['low noise', 'medium-low noise', 'medium-high noise', 'high noise'];

function readImage(entry) {
	if (typeof entry?.file !== 'string') return null;
	return {
		file: entry.file,
		itemId: entry.item_id ?? null,
		mediaRef: entry.media_ref ?? null,
		samples: Number.isInteger(entry.samples) ? entry.samples : 0,
		relative: Number.isFinite(entry.relative) ? entry.relative : null,
		bands: list(entry.bands)
	};
}

export function readLosses(data) {
	return {
		datasetId: data?.dataset_id ?? null,
		samples: Number.isInteger(data?.samples) ? data.samples : 0,
		images: list(data?.images).map(readImage).filter(Boolean)
	};
}

export function slowImages(losses) {
	return losses.images
		.filter((entry) => entry.relative !== null && entry.relative >= SLOW_RATIO && entry.samples >= MIN_SAMPLES)
		.sort((left, right) => right.relative - left.relative);
}

const times = (ratio) => `${ratio.toFixed(1)}×`;

export function ratioLabel(relative) {
	return `${times(relative)} the average loss`;
}

export function hardestBand(bands) {
	const ranked = (bands ?? []).map((ratio, index) => ({ ratio, index })).filter((entry) => Number.isFinite(entry.ratio));
	if (!ranked.length) return '';
	const top = ranked.reduce((best, entry) => (entry.ratio > best.ratio ? entry : best));
	return `hardest at ${BAND_NAMES[top.index]} (${times(top.ratio)})`;
}
