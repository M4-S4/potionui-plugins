import { test } from 'node:test';
import assert from 'node:assert/strict';
import { datasetSteps } from './workflow.js';

const item = (caption, state = 'active') => ({ id: caption, state, caption });
const shown = (steps) => steps.map(({ id, done, current, amount }) => [id, done, current, amount]);

test('an empty dataset starts at the images', () => {
	assert.deepEqual(shown(datasetSteps([])), [['images', false, true, ''], ['captions', false, false, ''], ['training', false, false, ''], ['result', false, false, '']]);
});

test('images without a caption make the captions the step to do, excluded images do not count', () => {
	assert.deepEqual(shown(datasetSteps([item('smiling'), item(''), item('', 'excluded')])).slice(0, 3), [['images', true, false, '2'], ['captions', false, true, '1 of 2'], ['training', false, false, '']]);
});

test('once every image has a caption the training is next, and it is the step of the New run page in any case', () => {
	assert.equal(datasetSteps([item('smiling')]).find(({ current }) => current).id, 'training');
	assert.equal(datasetSteps([item('')], undefined, true).find(({ current }) => current).id, 'training');
});
