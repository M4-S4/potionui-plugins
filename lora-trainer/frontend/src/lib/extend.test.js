import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addedStepsFailed, extensionView } from './extend.js';

const open = { refusal: null, step: 900, max_added: 19100, seconds_per_step: 2 };

test('steps to add show where the run goes and the time they take', () => {
	const view = extensionView(open, 300);
	assert.equal(view.ready, true);
	assert.match(view.note, /^Goes on from step 900 to step 1200, about 10 min/);
	assert.equal(extensionView({ ...open, seconds_per_step: null }, 300).note, 'Goes on from step 900 to step 1200.');
});

test('a number of steps out of bounds cannot be sent', () => {
	for (const added of [0, -1, 1.5, null, undefined, 19101]) {
		assert.deepEqual(extensionView(open, added), { refusal: '', error: 'Give a whole number from 1 to 19100', note: '', ready: false });
	}
	assert.equal(extensionView(open, 19100).ready, true);
});

test('a run that cannot go on gives the reason of the server', () => {
	assert.deepEqual(extensionView({ refusal: 'Cleaned up.', step: null, max_added: 0, seconds_per_step: null }, 300), {
		refusal: 'Cleaned up.', error: '', note: '', ready: false
	});
	assert.equal(extensionView(undefined, 300), null);
});

test('added steps that failed are told on the result, other errors are not', () => {
	assert.equal(addedStepsFailed({ finished_step: 900, error_message: 'Out of memory.' }), 'The added steps did not finish: Out of memory. The checkpoints made before are still here.');
	assert.equal(addedStepsFailed({ finished_step: 900, error_message: null }), '');
	assert.equal(addedStepsFailed({ finished_step: null, error_message: 'Out of memory.' }), '');
});
