import { test } from 'node:test';
import assert from 'node:assert/strict';
import { datasetSummary, datasetTabs, readyToTrain, runsOf, tabByKey } from './tabs.js';

const run = (state, dataset_id = 'd1', more = {}) => ({ state, dataset_id, ...more });
const item = (caption, state = 'active') => ({ id: caption, state, caption });

test('the tabs of a dataset count its images and the runs that have a result', () => {
	const shown = datasetTabs([item('a'), item('b', 'excluded')], [run('done'), run('selecting'), run('failed'), run('training')]);

	assert.deepEqual(shown, [
		{ id: 'dataset', label: 'Images', amount: 2 },
		{ id: 'new_run', label: 'Training', amount: '' },
		{ id: 'results', label: 'Results', amount: 2 }
	]);
	assert.deepEqual(datasetTabs([], []).map(({ amount }) => amount), ['', '', '']);
});

test('the arrow keys go around the tabs and other keys do nothing', () => {
	const tabs = datasetTabs([], []);

	assert.equal(tabByKey(tabs, 'dataset', 'ArrowRight'), 'new_run');
	assert.equal(tabByKey(tabs, 'results', 'ArrowRight'), 'dataset');
	assert.equal(tabByKey(tabs, 'dataset', 'ArrowLeft'), 'results');
	assert.equal(tabByKey(tabs, 'dataset', 'Enter'), null);
});

test('the runs of a dataset leave out those of the others', () => {
	assert.deepEqual(runsOf([run('done'), run('done', 'd2'), run('done', null)], 'd1'), [run('done')]);
});

test('a dataset is ready to train once it has active images and each has a caption', () => {
	assert.equal(readyToTrain([]), false);
	assert.equal(readyToTrain([item('', 'excluded')]), false);
	assert.equal(readyToTrain([item('smiling'), item('')]), false);
	assert.equal(readyToTrain([item('smiling'), item('', 'excluded')]), true);
});

test('the list says what each dataset holds and what waits for a choice', () => {
	const dataset = { id: 'd1', images: 15 };

	assert.deepEqual(datasetSummary(dataset, [run('done', 'd2')]), { text: '15 images · not trained yet', waiting: '' });
	assert.deepEqual(datasetSummary({ id: 'd1', images: 1 }, [run('done')]), { text: '1 image · 1 result', waiting: '' });
	assert.deepEqual(datasetSummary(dataset, [run('done'), run('selecting'), run('interrupted', 'd1', { interrupted_by: 'user' })]), {
		text: '15 images · 2 results · 1 interrupted run',
		waiting: '1 to export'
	});
	assert.deepEqual(datasetSummary(dataset, [run('interrupted', 'd1', { interrupted_by: 'server' })]), { text: '15 images', waiting: '' });
});
