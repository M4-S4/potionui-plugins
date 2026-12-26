import { test } from 'node:test';
import assert from 'node:assert/strict';
import { LOAD_TEST_POLL_MS, loadTestState, testAction, testImage, testView } from './loadTest.js';
import { answer, checkpoint, listed, merged } from './testSupport.js';

const exportedRun = (fields) =>
	answer([checkpoint('c1', 100), checkpoint('c2', 200, { exportable: false }), merged('m1', [100, 200])], {
		state: 'done',
		chosen_checkpoint_id: 'c1',
		output_model_id: 'model-1',
		...fields
	});

test('a LoRA never tried offers a short test generation', () => {
	assert.deepEqual(loadTestState(null), { text: '', action: 'Test the LoRA with a short generation', live: false });
});

test('the test generation is told in plain words, followed while it waits or runs, and offered again once it failed', () => {
	const states = Object.fromEntries(
		['pending', 'running', 'completed', 'failed', 'cancelled', 'unknown'].map((status) => [status, loadTestState({ generation_id: 'g1', status })])
	);

	assert.deepEqual(states, {
		pending: { text: 'The test generation is waiting to start.', action: '', live: true },
		running: { text: 'The test generation is running.', action: '', live: true },
		completed: { text: 'The test generation finished.', action: 'Test again', live: false },
		failed: { text: 'The test generation failed.', action: 'Test again', live: false },
		cancelled: { text: 'The test generation was cancelled.', action: 'Test again', live: false },
		unknown: { text: 'The test generation can no longer be found.', action: 'Test again', live: false }
	});
	assert.deepEqual(loadTestState({ generation_id: 'g1', status: 'paused' }), { text: 'paused', action: '', live: false });
});

test('the result is read again every three seconds while the test generation is followed', () => {
	assert.equal(LOAD_TEST_POLL_MS, 3000);
});

test('the exported checkpoint is tested as it is, without a name', () => {
	assert.deepEqual(testAction(exportedRun(), 'c1', ''), { label: 'Test', exportFirst: false, ready: true });
	assert.deepEqual(testAction(exportedRun({ chosen_checkpoint_id: 'm1' }), 'm1', ''), { label: 'Test', exportFirst: false, ready: true });
	for (const status of ['completed', 'failed', 'cancelled', 'unknown']) {
		assert.equal(testAction(exportedRun({ load_test: { generation_id: 'g1', status } }), 'c1', '').ready, true, status);
	}
});

test('another checkpoint is exported first under a valid name, then tested', () => {
	assert.deepEqual(testAction(exportedRun(), 'm1', 'ann'), { label: 'Export and test', exportFirst: true, ready: true });
	assert.deepEqual(testAction(exportedRun(), 'm1', ''), { label: 'Export and test', exportFirst: true, ready: false });
	assert.equal(testAction(exportedRun(), 'm1', '!!').ready, false);
	assert.equal(testAction(exportedRun(), 'c2', 'ann').ready, false);
	assert.deepEqual(testAction(answer([checkpoint('c1', 100)]), 'c1', 'ann'), { label: 'Export and test', exportFirst: true, ready: true });
	assert.equal(testAction(exportedRun({ output_model_id: null }), 'c1', 'ann').exportFirst, true);
});

test('no test can start while one is followed, nor for a run that cannot be exported or a checkpoint that is not listed', () => {
	for (const status of ['pending', 'running']) {
		const run = exportedRun({ load_test: { generation_id: 'g1', status } });
		assert.equal(testAction(run, 'c1', '').ready, false, status);
		assert.equal(testAction(run, 'm1', 'ann').ready, false, status);
	}
	for (const state of ['exporting', 'cancelled', 'failed']) {
		assert.equal(testAction(exportedRun({ state }), 'c1', 'ann').ready, false, state);
		assert.equal(testAction(exportedRun({ state }), 'm1', 'ann').ready, false, state);
	}
	assert.deepEqual(testAction(exportedRun(), 'gone', 'ann'), { label: 'Test', exportFirst: false, ready: false });
});

test('the last test names the exported checkpoint, tells its status and asks for its image only once completed', () => {
	assert.equal(testView(exportedRun()), null);
	assert.deepEqual(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'completed' } })), {
		title: 'Test · Step 100',
		text: 'The test generation finished.',
		generationId: 'g1',
		completed: true
	});
	assert.deepEqual(testView(exportedRun({ chosen_checkpoint_id: 'm1', load_test: { generation_id: 'g2', status: 'running' } })), {
		title: 'Test · Merged',
		text: 'The test generation is running.',
		generationId: 'g2',
		completed: false
	});
	assert.equal(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'pending' } })).completed, false);
	assert.equal(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'failed' } })).text, 'The test generation failed.');
	assert.equal(testView(exportedRun({ chosen_checkpoint_id: 'gone', load_test: { generation_id: 'g1', status: 'failed' } })).title, 'Test');
});

test('the test image is the first image file of the generation, medium on the page and full size when opened', () => {
	const files = [
		{ id: 'v1', file_type: 'VIDEO', mime_type: 'video/mp4' },
		{ id: 'f/2', file_type: 'IMAGE', mime_type: 'image/png' },
		{ id: 'f3', file_type: 'IMAGE', mime_type: 'image/png' }
	];

	assert.deepEqual(testImage({ files }), { src: '/api/media/files/f%2F2?size=medium', href: '/api/media/files/f%2F2' });
	assert.deepEqual(testImage({ files: [{ id: 7, file_type: null, mime_type: 'image/webp' }] }), { src: '/api/media/files/7?size=medium', href: '/api/media/files/7' });
	assert.deepEqual(testImage({ files: [{ id: 'a', file_type: 'image' }] }).href, '/api/media/files/a');
});

test('a generation without an image file gives no test image', () => {
	for (const generation of [null, {}, { files: null }, { files: [] }, { files: [{ id: 'v1', file_type: 'VIDEO', mime_type: 'video/mp4' }] }, { files: [{ file_type: 'IMAGE' }] }, { files: [{ id: '', mime_type: 'image/png' }] }]) {
		assert.equal(testImage(generation), null, JSON.stringify(generation));
	}
});
