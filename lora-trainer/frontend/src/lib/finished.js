import { pickedCheckpoint, resultGrid } from './checkpoints.js';
import { formatBytes, serverTime } from './format.js';
import { DONE, EXPORTING, SELECTING } from './runStates.js';
import { above, isObject, list, textOf } from './values.js';

const BADGES = { [SELECTING]: 'To export', [EXPORTING]: 'Exporting', [DONE]: 'Exported' };
const UNKNOWN_MODEL = 'Training';
const GONE = 'The model file is no longer on the server';

export function trainedOn(run) {
	const base = run?.base_model;
	const file = textOf(base?.file);
	return { family: textOf(base?.family) || UNKNOWN_MODEL, file: file || GONE, size: file ? formatBytes(base.file_size) : '' };
}

export function stepsText({ step, config }) {
	const planned = config?.training?.max_steps;
	if (!Number.isInteger(planned)) return '';
	return above(step) && step < planned ? `${step} of ${planned} steps` : `${planned} steps`;
}

export function finishedCard(run) {
	const exported = run.state === DONE;
	return {
		id: run.id,
		run,
		...trainedOn(run),
		steps: stepsText(run),
		badge: BADGES[run.state] ?? run.state,
		exported,
		when: exported ? { label: 'Exported', date: serverTime(run.finished_at) } : { label: 'Finished', date: serverTime(run.updated_at) }
	};
}

export function readFinished(data) {
	const runs = list(data?.runs)
		.filter((run) => isObject(run) && typeof run.id === 'string')
		.map(finishedCard);
	const total = Number.isInteger(data?.total) ? data.total : runs.length;
	return { total, runs, more: Math.max(total - runs.length, 0) };
}

export function showAllLabel(more) {
	return `Show all (${more} more)`;
}

export function coverSample(result) {
	const { rows } = resultGrid(result);
	const picked = rows.find((row) => row.id === pickedCheckpoint(result));
	return [picked, ...rows].find((row) => row?.samples.length)?.samples[0].name ?? null;
}
