import { itemCounts } from './items.js';
import { hasResult, isStopped, toExport } from './runs.js';
import { DATASET, DATASET_TABS, NEW_RUN, RESULTS } from './view.js';

const LABELS = { [DATASET]: 'Images', [NEW_RUN]: 'Training', [RESULTS]: 'Results' };
const KEY_STEPS = { ArrowRight: 1, ArrowLeft: -1 };

export function runsOf(runs, datasetId) {
	return runs.filter((run) => run.dataset_id === datasetId);
}

export function datasetTabs(items, runs) {
	const amounts = { [DATASET]: items.length, [RESULTS]: runs.filter(hasResult).length };
	return DATASET_TABS.map((id) => ({ id, label: LABELS[id], amount: amounts[id] || '' }));
}

export function tabByKey(tabs, current, key) {
	const step = KEY_STEPS[key];
	if (!step) return null;
	const index = tabs.findIndex(({ id }) => id === current);
	return tabs[(index + step + tabs.length) % tabs.length].id;
}

export function readyToTrain(items, style) {
	const { active, uncaptioned } = itemCounts(items, style);
	return active > 0 && uncaptioned === 0;
}

function counted(amount, one, many) {
	return `${amount} ${amount === 1 ? one : many}`;
}

export function datasetSummary(dataset, runs) {
	const own = runsOf(runs, dataset.id);
	const results = own.filter(hasResult).length;
	const interrupted = own.filter(isStopped).length;
	const parts = [counted(dataset.images, 'image', 'images')];
	if (results) parts.push(counted(results, 'result', 'results'));
	if (interrupted) parts.push(counted(interrupted, 'interrupted run', 'interrupted runs'));
	if (!own.length) parts.push('not trained yet');
	const waiting = own.filter(toExport).length;
	return { text: parts.join(' · '), waiting: waiting ? `${waiting} to export` : '' };
}
