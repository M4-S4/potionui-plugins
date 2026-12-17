import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DATASET, DATASETS, datasetView, listView } from './view.js';

test('the page opens on the list of datasets', () => {
	assert.deepEqual(listView(), { screen: DATASETS, datasetId: null });
	assert.equal(DATASETS, 'datasets');
});

test('opening a dataset shows its screen, going back shows the list again', () => {
	assert.deepEqual(datasetView('d1'), { screen: DATASET, datasetId: 'd1' });
	assert.equal(DATASET, 'dataset');
	assert.notEqual(listView().screen, datasetView('d1').screen);
});
