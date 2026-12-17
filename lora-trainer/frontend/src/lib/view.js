import { hasResult } from './runs.js';

export const DATASETS = 'datasets';
export const DATASET = 'dataset';
export const NEW_RUN = 'new_run';
export const RUN = 'run';
export const RESULT = 'result';

function view(screen, datasetId, runId) {
	return { screen, datasetId, runId };
}

export function listView() {
	return view(DATASETS, null, null);
}

export function datasetView(datasetId) {
	return view(DATASET, datasetId, null);
}

export function newRunView(datasetId) {
	return view(NEW_RUN, datasetId, null);
}

export function runView(runId) {
	return view(RUN, null, runId);
}

export function resultView(runId) {
	return view(RESULT, null, runId);
}

export function openRun(run) {
	return hasResult(run) ? resultView(run.id) : runView(run.id);
}
