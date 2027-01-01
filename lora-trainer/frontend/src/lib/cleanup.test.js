import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cacheConfirm, cacheEstimate, freedNote, purgeConfirm, purgeEstimate } from './cleanup.js';

test('the space a clean up frees is told in a readable size, and nothing is offered when nothing is left', () => {
	assert.deepEqual(purgeEstimate({ bytes: 1024 ** 3 * 2.5 }), { size: '2.5 GB', text: 'Cleaning up frees 2.5 GB.', ready: true });
	assert.deepEqual(purgeEstimate({ bytes: 1 }), { size: '1 B', text: 'Cleaning up frees 1 B.', ready: true });
	assert.deepEqual(purgeEstimate({ bytes: 0 }), { size: '0 B', text: 'Nothing is left to clean up.', ready: false });
	for (const bytes of ['1024', null, -1]) {
		assert.deepEqual(purgeEstimate({ bytes }), { size: '', text: 'Nothing is left to clean up.', ready: false }, String(bytes));
	}
});

test('the clean up asks first, with the size and what goes and what stays', () => {
	const done = purgeConfirm({ state: 'done', chosen_checkpoint_id: 'c1' }, '2.5 GB');
	const failed = purgeConfirm({ state: 'failed', chosen_checkpoint_id: null }, '1.0 GB');

	assert.deepEqual(done, {
		title: 'Clean up run',
		message:
			'Free 2.5 GB? Goes: the checkpoints that were not exported last, the optimizer states and the caches. Stays: the exported LoRA, the samples and the journal.',
		variant: 'danger',
		confirmLabel: 'Clean up'
	});
	assert.equal(failed.message, 'Free 1.0 GB? Goes: the checkpoints, the optimizer states and the caches. Stays: the samples and the journal.');
	assert.equal(purgeConfirm({ chosen_checkpoint_id: '' }, '1 B').message, 'Free 1 B? Goes: the checkpoints, the optimizer states and the caches. Stays: the samples and the journal.');
});

test('the space freed by the clean up is told in a readable size', () => {
	assert.equal(freedNote({ bytes: 1536 }), 'Freed 1.5 KB.');
	assert.equal(freedNote({ bytes: 0 }), 'Freed 0 B.');
});

test('the cache size is told with its use, and an empty cache cannot be cleared', () => {
	assert.deepEqual(cacheEstimate({ bytes: 3 * 1024 * 1024 }), {
		size: '3.0 MB',
		text: 'Encoded captions and prepared images kept for every run: 3.0 MB.',
		ready: true
	});
	assert.deepEqual(cacheEstimate({ bytes: 0 }), { size: '0 B', text: 'The cache is empty.', ready: false });
	assert.deepEqual(cacheEstimate({}), { size: '', text: 'The cache is empty.', ready: false });
});

test('clearing the cache asks first and says what the next runs will redo', () => {
	assert.deepEqual(cacheConfirm('3.0 MB'), {
		title: 'Clear cache',
		message: 'Free 3.0 MB? The next runs encode their captions and prepare their images again. Runs and models stay.',
		variant: 'danger',
		confirmLabel: 'Clear cache'
	});
});
