import { resultGrid } from './checkpoints.js';
import { toggleSelected } from './items.js';
import { renderState } from './renders.js';
import { resultActions } from './runs.js';
import { list } from './values.js';

const MERGE_MIN = 2;
const MERGE = 'Merge steps';

function tickedCount(run, ticked) {
	const mergeable = resultGrid(run).rows.filter((row) => row.mergeable).map((row) => row.id);
	return mergeable.filter((id) => list(ticked).includes(id)).length;
}

export function toggleTicked(rows, ticked, id) {
	const kept = toggleSelected(ticked, id);
	return rows.filter((row) => row.mergeable && kept.includes(row.id)).map((row) => row.id);
}

export function mergeShown(run, ticked) {
	return tickedCount(run, ticked) >= MERGE_MIN;
}

export function mergeReady(run, ticked) {
	return resultActions(run).export && mergeShown(run, ticked) && !renderState(run.render).live;
}

export function mergeLabel(run, ticked) {
	return mergeShown(run, ticked) ? `Merge ${tickedCount(run, ticked)} steps` : MERGE;
}
