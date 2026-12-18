import { recipeLabel } from './datasetForm.js';
import { serverTime } from './format.js';
import { resultGrid } from './result.js';

export const HOME_CHECKPOINTS = 5;
const DONE = 'done';
const SELECTING = 'selecting';
const BADGES = { [SELECTING]: 'To export', exporting: 'Exporting', [DONE]: 'Exported' };
const NO_SCORE = 'no score';
const HIGHEST = 'Highest score';
const NO_DATASET = 'Dataset deleted';

function isObject(value) {
	return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function finishedCard(run) {
	const dataset = isObject(run.dataset) ? run.dataset : null;
	const exported = run.state === DONE;
	return {
		id: run.id,
		run,
		title: dataset?.name ?? NO_DATASET,
		subtitle: dataset ? `${recipeLabel(dataset.recipe)} · ${dataset.trigger_word} ${dataset.class_word}` : '',
		cover: dataset?.cover ?? null,
		badge: BADGES[run.state] ?? run.state,
		toExport: run.state === SELECTING,
		exported,
		when: exported ? { label: 'Exported', date: serverTime(run.finished_at) } : { label: 'Finished', date: serverTime(run.updated_at) }
	};
}

export function readFinished(data) {
	const runs = (Array.isArray(data?.runs) ? data.runs : []).filter((run) => isObject(run) && typeof run.id === 'string').map(finishedCard);
	const total = Number.isInteger(data?.total) ? data.total : runs.length;
	return { total, runs, more: Math.max(total - runs.length, 0) };
}

export function homeCheckpoints(result) {
	const rows = resultGrid(result).rows;
	return {
		rows: rows.slice(0, HOME_CHECKPOINTS).map((row) => ({
			id: row.id,
			title: row.merged ? 'Merged' : `Step ${row.step}`,
			detail: row.merged || (row.best ? HIGHEST : ''),
			score: row.score || NO_SCORE,
			width: row.score ? Math.round(Number(row.score) * 100) : 0,
			best: row.best
		})),
		hidden: Math.max(rows.length - HOME_CHECKPOINTS, 0)
	};
}

export function previewRow(result, chosenId) {
	const rows = resultGrid(result).rows;
	const chosen = rows.find((row) => row.id === chosenId);
	const shown = chosen ?? rows.find((row) => row.best) ?? rows.find((row) => !row.merged);
	if (!shown) return null;
	const title = shown.merged ? 'Merged' : `Step ${shown.step}`;
	return { title: !chosen && shown.best ? `${title} (highest score)` : title, cells: shown.cells, merged: Boolean(shown.merged) };
}

export function showAllLabel(more) {
	return `Show all (${more} more)`;
}
