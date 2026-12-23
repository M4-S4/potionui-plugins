import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pixelShare } from './sizes.js';

test('the share of the measured pixels is the mean over the sizes trained', () => {
	assert.equal(pixelShare(1048576, [1048576]), 1);
	assert.equal(pixelShare(1048576, [1048576, 589824]), 0.78125);
	assert.equal(pixelShare(1048576, [589824]), 0.5625);
});

test('an unknown measure or an unknown size leaves the time as measured', () => {
	assert.equal(pixelShare(undefined, [589824]), 1);
	assert.equal(pixelShare(1048576, []), 1);
	assert.equal(pixelShare(1048576, [undefined]), 1);
	assert.equal(pixelShare(1048576, undefined), 1);
});
