import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resultGrid } from './checkpoints.js';
import { mergeLabel, mergeReady, mergeShown, toggleTicked } from './merge.js';
import { answer, checkpoint, drawing, merged } from './testSupport.js';

test('a merge needs two ticked steps of a finished run and no drawing in progress', () => {
	const steps = [checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false }), merged('m1', [100, 200])];
	for (const state of ['selecting', 'done']) {
		const run = answer(steps, { state });
		assert.equal(mergeReady(run, ['c1', 'c2']), true, state);
		assert.equal(mergeReady(run, ['c1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'c1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'c3']), false, state);
		assert.equal(mergeReady(run, ['c1', 'm1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'gone']), false, state);
		assert.equal(mergeReady({ ...run, render: drawing() }, ['c1', 'c2']), false, state);
	}
	for (const state of ['exporting', 'cancelled']) assert.equal(mergeReady(answer(steps, { state }), ['c1', 'c2']), false, state);
});

test('the merge button shows once two steps that can be merged are ticked', () => {
	const run = answer([checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false }), merged('m1', [100, 200])]);

	assert.equal(mergeShown(run, []), false);
	assert.equal(mergeShown(run, ['c1']), false);
	assert.equal(mergeShown(run, ['c1', 'c1']), false);
	assert.equal(mergeShown(run, ['c1', 'c3', 'm1']), false);
	assert.equal(mergeShown(run, ['c1', 'c2']), true);
	assert.equal(mergeShown({ ...run, render: drawing() }, ['c1', 'c2']), true);
	assert.equal(mergeShown(run, null), false);
});

test('the merge button counts the steps that will be merged once two or more are ticked', () => {
	const run = answer([checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300), checkpoint('c4', 400, { exportable: false }), merged('m1', [100, 200])]);

	assert.equal(mergeLabel(run, []), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c4', 'm1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c2']), 'Merge 2 steps');
	assert.equal(mergeLabel(run, ['c1', 'c2', 'c3', 'c4']), 'Merge 3 steps');
	assert.equal(mergeLabel(run, null), 'Merge steps');
});

test('ticking keeps the order of the list whatever the order of the clicks, and drops what can no longer be merged', () => {
	const steps = [checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300)];
	const { rows } = resultGrid(answer(steps));
	const both = toggleTicked(rows, toggleTicked(rows, [], 'c1'), 'c3');

	assert.deepEqual(both, ['c3', 'c1']);
	assert.deepEqual(toggleTicked(rows, both, 'c3'), ['c1']);
	const cleaned = resultGrid(answer([{ ...steps[0], exportable: false }, steps[1], steps[2]])).rows;
	assert.deepEqual(toggleTicked(cleaned, both, 'c2'), ['c3', 'c2']);
});
