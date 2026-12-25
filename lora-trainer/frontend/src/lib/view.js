import { hasResult } from './runs.js';

export const DATASETS = 'datasets';
export const DATASET = 'dataset';
export const NEW_RUN = 'new_run';
export const RESULTS = 'results';
export const RUN = 'run';
export const RESULT = 'result';
export const NEW_DATASET = 'new_dataset';

function view(screen, datasetId, runId) {
	return { screen, datasetId, runId };
}

export function listView() {
	return view(DATASETS, null, null);
}

export function datasetView(datasetId) {
	return view(DATASET, datasetId, null);
}

export function newDatasetView() {
	return view(NEW_DATASET, null, null);
}

export function newRunView(datasetId) {
	return view(NEW_RUN, datasetId, null);
}

export function resultsView(datasetId) {
	return view(RESULTS, datasetId, null);
}

export function runView(runId, datasetId = null) {
	return view(RUN, datasetId, runId);
}

export function resultView(runId, datasetId = null) {
	return view(RESULT, datasetId, runId);
}

export function openRun(run) {
	const open = hasResult(run) ? resultView : runView;
	return open(run.id, run.dataset_id);
}

const TABS = { [RUN]: NEW_RUN, [RESULT]: RESULTS };

export function tabOf({ screen }) {
	return TABS[screen] ?? screen;
}

const HASH = '#';
const SEPARATOR = '/';
const ID = /^[0-9A-Za-z]{1,64}$/;
const BY_DATASET = { [DATASET]: datasetView, [NEW_RUN]: newRunView, [RESULTS]: resultsView };
export const DATASET_TABS = Object.keys(BY_DATASET);
const BY_RUN = { [RUN]: runView, [RESULT]: resultView };

export function viewHash(shown) {
	const id = shown.runId ?? shown.datasetId;
	return id ? `${HASH}${shown.screen}${SEPARATOR}${id}` : '';
}

export function viewOfHash(hash) {
	const [screen, id, ...rest] = String(hash ?? '').replace(HASH, '').split(SEPARATOR);
	const make = BY_DATASET[screen] ?? BY_RUN[screen];
	return make && ID.test(id ?? '') && !rest.length ? make(id) : listView();
}
