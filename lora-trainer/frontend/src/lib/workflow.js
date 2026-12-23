import { itemCounts } from './items.js';

export const IMAGES = 'images';
export const CAPTIONS = 'captions';
export const TRAINING = 'training';
export const RESULT = 'result';
const LABELS = { [IMAGES]: 'Images', [CAPTIONS]: 'Captions', [TRAINING]: 'Training', [RESULT]: 'Result' };

function amounts(items, style) {
	const { active, uncaptioned } = itemCounts(items, style);
	return {
		[IMAGES]: { done: active > 0, amount: active ? `${active}` : '' },
		[CAPTIONS]: { done: active > 0 && uncaptioned === 0, amount: active ? `${active - uncaptioned} of ${active}` : '' }
	};
}

export function datasetSteps(items, style, training = false) {
	const known = amounts(items, style);
	const current = training ? TRAINING : Object.keys(known).find((name) => !known[name].done) ?? TRAINING;
	return Object.entries(LABELS).map(([id, label]) => ({ id, label, done: known[id]?.done === true, current: id === current, amount: known[id]?.amount ?? '' }));
}
