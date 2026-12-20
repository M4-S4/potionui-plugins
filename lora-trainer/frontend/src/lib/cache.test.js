import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cacheConfirm, cacheEstimate } from './cache.js';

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
