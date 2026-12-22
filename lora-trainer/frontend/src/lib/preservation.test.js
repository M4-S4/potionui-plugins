import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isPreserving, slowdown, withPreservation } from './preservation.js';

test('the preservation is on only with a weight above zero', () => {
	assert.equal(isPreserving({ preservation: 1 }), true);
	assert.equal(isPreserving({ preservation: '0.5' }), true);
	for (const options of [{ preservation: 0 }, { preservation: '' }, {}, null, undefined]) assert.equal(isPreserving(options), false);
});

test('turning the preservation on or off sets it to every step and leaves the other options', () => {
	const form = { rank: 16, preservation: 0, preservation_every: 4 };

	assert.deepEqual(withPreservation(form, true), { rank: 16, preservation: 1, preservation_every: 1 });
	assert.deepEqual(withPreservation({ ...form, preservation: 3 }, false), { rank: 16, preservation: 0, preservation_every: 1 });
	assert.equal(form.preservation_every, 4);
});

test('the slowdown counts only the steps that preserve', () => {
	assert.equal(slowdown(3, { preservation: 1, preservation_every: 1 }), 3);
	assert.equal(slowdown(3, { preservation: 1 }), 3);
	assert.equal(slowdown(3, { preservation: 1, preservation_every: 4 }), 1.5);
	assert.equal(slowdown(3, { preservation: 0, preservation_every: 1 }), 1);
	assert.equal(slowdown(3, null), 1);
	assert.equal(slowdown(3, { preservation: 1, preservation_every: '' }), 3);
	assert.equal(slowdown(undefined, { preservation: 1 }), 1);
});
