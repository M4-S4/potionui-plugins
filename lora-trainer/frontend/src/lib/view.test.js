import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DATASET, DATASETS, DATASET_TABS, NEW_DATASET, NEW_RUN, RESULT, RESULTS, RUN, datasetView, listView, newDatasetView, newRunView, openRun, resultView, resultsView, runView, tabOf, viewHash, viewOfHash } from './view.js';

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
	assert.equal(new Set([DATASETS, DATASET, NEW_RUN, RESULTS, RUN, RESULT]).size, 6);
});

test('a dataset has three tabs, each with its own address', () => {
	assert.deepEqual(DATASET_TABS, [DATASET, NEW_RUN, RESULTS]);
	assert.deepEqual(resultsView('D1'), { screen: RESULTS, datasetId: 'D1', runId: null });
	assert.equal(viewHash(resultsView('D1')), '#results/D1');
});

test('the result of a run is shown by the id of the run', () => {
	assert.deepEqual(resultView('r1'), { screen: RESULT, datasetId: null, runId: 'r1' });
	assert.equal(RESULT, 'result');
});

test('a run opened from the list shows its result once training finished, else the run itself', () => {
	const opened = Object.fromEntries(
		['training', 'interrupted', 'selecting', 'exporting', 'done', 'failed', 'cancelled'].map((state) => [state, openRun({ id: 'r1', state })])
	);

	assert.deepEqual(opened, {
		training: runView('r1'),
		interrupted: runView('r1'),
		selecting: resultView('r1'),
		exporting: resultView('r1'),
		done: resultView('r1'),
		failed: runView('r1'),
		cancelled: runView('r1')
	});
});

test('a screen is written in the address after a hash and read back from it', () => {
	for (const shown of [datasetView('D1'), newRunView('D1'), resultsView('D1'), runView('01MA7PT2TM12JVJ3RAXM2004MB'), resultView('R1')]) {
		assert.deepEqual(viewOfHash(viewHash(shown)), shown);
	}
	assert.equal(viewHash(resultView('R1')), '#result/R1');
	assert.equal(viewHash(newRunView('D1')), '#new_run/D1');
	assert.equal(viewHash(listView()), '');
});

test('an empty, unknown or malformed hash opens the list', () => {
	for (const hash of ['', '#', null, undefined, '#datasets', '#result', '#result/', '#nope/R1', '#result/R1/x', '#run/../x', '#run/a b']) {
		assert.deepEqual(viewOfHash(hash), listView(), String(hash));
	}
});

test('a run belongs to the Training tab and a result to the Results tab, with the dataset it was opened from', () => {
	assert.equal(tabOf(runView('r1', 'd1')), NEW_RUN);
	assert.equal(tabOf(resultView('r1', 'd1')), RESULTS);
	assert.equal(tabOf(datasetView('d1')), DATASET);
	assert.deepEqual(openRun({ id: 'r1', state: 'done', dataset_id: 'd1' }), resultView('r1', 'd1'));
});

test('the new dataset screen has no address of its own', () => {
	assert.equal(newDatasetView().screen, NEW_DATASET);
	assert.equal(viewHash(newDatasetView()), '');
});
