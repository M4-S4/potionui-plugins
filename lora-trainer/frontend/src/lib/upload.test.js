import { test } from 'node:test';
import assert from 'node:assert/strict';
import { IMAGE_FILES, failedNotes, uploadFiles, uploadLabel } from './upload.js';

const file = (name) => ({ name });
const stored = (id) => ({ ok: true, data: { id } });
const refused = (message) => ({ ok: false, error: { code: 'upload_failed', message, status: 400 } });

test('the file chooser offers images only', () => {
	assert.equal(IMAGE_FILES, 'image/*');
});

test('each file is sent in turn and becomes a reference to the Library item the server made', async () => {
	const sent = [];
	const send = async (one) => {
		sent.push(one.name);
		return stored(`u-${one.name}`);
	};

	const result = await uploadFiles(send, [file('a.png'), file('b.jpg')]);

	assert.deepEqual(sent, ['a.png', 'b.jpg']);
	assert.deepEqual(result, {
		refs: [
			{ kind: 'library', item_id: 'u-a.png' },
			{ kind: 'library', item_id: 'u-b.jpg' }
		],
		failed: [],
		cancelled: false
	});
});

test('a numeric item id is kept as text', async () => {
	const result = await uploadFiles(async () => stored(42), [file('a.png')]);

	assert.deepEqual(result.refs, [{ kind: 'library', item_id: '42' }]);
});

test('a refused file is named with the sentence of the server and the others still go', async () => {
	const answers = { 'a.png': refused('File type not allowed'), 'b.png': stored('u2') };

	const result = await uploadFiles(async (one) => answers[one.name], [file('a.png'), file('b.png')]);

	assert.deepEqual(result.refs, [{ kind: 'library', item_id: 'u2' }]);
	assert.deepEqual(result.failed, [{ name: 'a.png', message: 'File type not allowed' }]);
});

test('an answer without an item id counts as a failure, not as an image', async () => {
	for (const data of [{ id: null }, { id: '' }, {}, null]) {
		const result = await uploadFiles(async () => ({ ok: true, data }), [file('a.png')]);

		assert.deepEqual(result.refs, []);
		assert.deepEqual(result.failed, [{ name: 'a.png', message: 'The server kept no Library item for this file' }]);
	}
});

test('progress names the file being sent, its rank and how far it went', async () => {
	const seen = [];
	const send = async (one, onPercent) => {
		onPercent(50);
		return stored(one.name);
	};

	await uploadFiles(send, [file('a.png'), file('b.png')], { onProgress: (step) => seen.push(step) });

	assert.deepEqual(seen, [
		{ done: 0, total: 2, percent: 0 },
		{ done: 0, total: 2, percent: 50 },
		{ done: 1, total: 2, percent: 0 },
		{ done: 1, total: 2, percent: 50 }
	]);
});

test('the signal goes with each file', async () => {
	const controller = new AbortController();
	const signals = [];

	await uploadFiles(async (one, onPercent, signal) => (signals.push(signal), stored(one.name)), [file('a.png'), file('b.png')], { signal: controller.signal });

	assert.deepEqual(signals, [controller.signal, controller.signal]);
});

test('a cancel stops before the next file, keeps the files already stored and reports no failure for the one cut', async () => {
	const controller = new AbortController();
	const send = async (one) => {
		if (one.name === 'b.png') {
			controller.abort();
			return { ok: false, error: { code: 'network_error', message: 'Could not reach the server', status: 0 } };
		}
		return stored(one.name);
	};

	const result = await uploadFiles(send, [file('a.png'), file('b.png'), file('c.png')], { signal: controller.signal });

	assert.deepEqual(result, { refs: [{ kind: 'library', item_id: 'a.png' }], failed: [], cancelled: true });
});

test('a signal already cancelled sends nothing', async () => {
	const controller = new AbortController();
	controller.abort();
	let calls = 0;

	const result = await uploadFiles(async () => (calls++, stored('x')), [file('a.png')], { signal: controller.signal });

	assert.equal(calls, 0);
	assert.deepEqual(result, { refs: [], failed: [], cancelled: true });
});

test('no file chosen sends nothing', async () => {
	assert.deepEqual(await uploadFiles(async () => stored('x'), []), { refs: [], failed: [], cancelled: false });
	assert.deepEqual(await uploadFiles(async () => stored('x'), null), { refs: [], failed: [], cancelled: false });
});

test('the label counts from one and rounds the percent', () => {
	assert.equal(uploadLabel({ done: 0, total: 17, percent: 0 }), 'Uploading 1 of 17 · 0%');
	assert.equal(uploadLabel({ done: 2, total: 17, percent: 44.6 }), 'Uploading 3 of 17 · 45%');
});

test('failures are named one by one up to three, then counted', () => {
	assert.deepEqual(failedNotes([]), []);
	assert.deepEqual(failedNotes([{ name: 'a.png', message: 'Too large' }]), ['a.png was not uploaded: Too large']);
	const many = ['a', 'b', 'c', 'd', 'e'].map((name) => ({ name, message: 'No' }));
	assert.deepEqual(failedNotes(many), ['a was not uploaded: No', 'b was not uploaded: No', 'c was not uploaded: No', '2 more files were not uploaded']);
	assert.deepEqual(failedNotes(many.slice(0, 3)), ['a was not uploaded: No', 'b was not uploaded: No', 'c was not uploaded: No']);
	assert.deepEqual(failedNotes(many.slice(0, 4)), ['a was not uploaded: No', 'b was not uploaded: No', 'c was not uploaded: No', '1 more file was not uploaded']);
});
