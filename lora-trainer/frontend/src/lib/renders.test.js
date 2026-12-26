import { test } from 'node:test';
import assert from 'node:assert/strict';
import { renderFinished, renderState } from './renders.js';
import { drawing } from './testSupport.js';

test('a drawing in progress is followed with the image being drawn, and an ended one says only why it failed', () => {
	const idle = { live: false, text: '', failed: false, refine: false, progress: null };
	assert.deepEqual(renderState(null), idle);
	assert.deepEqual(renderState(drawing()), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ done: 0, total: 2 })), { live: true, text: 'Drawing the samples · image 1 of 2', failed: false, refine: false, progress: 0 });
	assert.deepEqual(renderState(drawing({ done: 1, total: 2 })), { live: true, text: 'Drawing the samples · image 2 of 2', failed: false, refine: false, progress: 50 });
	assert.deepEqual(renderState(drawing({ done: 2, total: 2 })), { live: true, text: 'Drawing the samples · image 2 of 2', failed: false, refine: false, progress: 100 });
	assert.deepEqual(renderState(drawing({ done: null, total: 2 })), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ done: 1, total: 0 })), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ status: 'done', done: 2, total: 2 })), { ...idle });
	assert.deepEqual(renderState(drawing({ status: 'stopped', message: 'A generation needed the card.' })), { ...idle, text: 'A generation needed the card.', failed: true });
	assert.deepEqual(renderState(drawing({ status: 'failed' })), { ...idle, text: 'The samples could not be drawn.', failed: true });
});

test('a refinement of the score is told as such while it runs and when it fails', () => {
	assert.deepEqual(renderState(drawing({ refine: true, done: 2, total: 8 })), { live: true, text: 'Refining the score · image 3 of 8', failed: false, refine: true, progress: 25 });
	assert.deepEqual(renderState(drawing({ refine: true })), { live: true, text: 'Refining the score…', failed: false, refine: true, progress: null });
	assert.deepEqual(renderState(drawing({ refine: true, status: 'failed' })), { live: false, text: 'The score could not be refined.', failed: true, refine: true, progress: null });
	assert.deepEqual(renderState(drawing({ refine: true, status: 'done' })), { live: false, text: '', failed: false, refine: true, progress: null });
	assert.equal(renderState(drawing({ refine: 'true', done: 0, total: 2 })).text, 'Drawing the samples · image 1 of 2');
});

test('the scores are computed again only when the drawing followed on the page has just finished', () => {
	assert.equal(renderFinished(drawing(), drawing({ status: 'done' })), true);
	assert.equal(renderFinished(drawing({ status: 'done' }), drawing({ status: 'done' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'failed' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'done', checkpoint_id: 'c1' })), false);
	assert.equal(renderFinished(null, drawing({ status: 'done' })), false);
});
