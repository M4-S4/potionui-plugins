import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DATASET, DATASETS, NEW_RUN, RUN, datasetView, listView, newRunView, runView } from './view.js';

test('the page opens on the list of datasets', () => {
	assert.deepEqual(listView(), { screen: DATASETS, datasetId: null, runId: null });
	assert.equal(DATASETS, 'datasets');
});

test('opening a dataset shows its screen, going back shows the list again', () => {
	assert.deepEqual(datasetView('d1'), { screen: DATASET, datasetId: 'd1', runId: null });
	assert.equal(DATASET, 'dataset');
	assert.notEqual(listView().screen, datasetView('d1').screen);
});

test('a new run is prepared for one dataset, and a run is shown by its id', () => {
	assert.deepEqual(newRunView('d1'), { screen: NEW_RUN, datasetId: 'd1', runId: null });
	assert.deepEqual(runView('r1'), { screen: RUN, datasetId: null, runId: 'r1' });
	assert.equal(new Set([DATASETS, DATASET, NEW_RUN, RUN]).size, 4);
});
