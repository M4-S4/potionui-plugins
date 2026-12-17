import { test } from 'node:test';
import assert from 'node:assert/strict';
import { addedNotes, createSampleImages, createThumbnails, refOf, refsOf } from './media.js';

const library = (itemId, mediaType = 'image') => ({ key: itemId, mediaType, origin: { kind: 'library', itemId } });
const history = (generationId, fileId, mediaType = 'image') => ({ key: `${generationId}:${fileId}`, mediaType, origin: { kind: 'history', generationId, fileId } });
const kit = (kitItem) => ({ key: `kit:${kitItem?.id}`, mediaType: kitItem?.kind ?? null, origin: { kind: 'kit', kitId: 'k1', itemId: kitItem?.id }, kitItem });

test('a Library pick becomes the library reference the server takes', () => {
	assert.deepEqual(refOf(library('up1')), { kind: 'library', item_id: 'up1' });
});

test('a History pick becomes a history reference with its file id as text', () => {
	assert.deepEqual(refOf(history('g1', 'f9')), { kind: 'history', generation_id: 'g1', file_id: 'f9' });
	assert.deepEqual(refOf(history('g1', 42)), { kind: 'history', generation_id: 'g1', file_id: '42' });
});

test('a kit image is the Library item it points at', () => {
	assert.deepEqual(refOf(kit({ id: 'ki1', kind: 'image', media_ref: 'up7', missing: false })), { kind: 'library', item_id: 'up7' });
});

test('a pick that names no image gives no reference', () => {
	assert.equal(refOf(library('up1', 'video')), null);
	assert.equal(refOf(history('g1', 'f1', 'audio')), null);
	assert.equal(refOf(history('g1', Number.NaN)), null);
	assert.equal(refOf(history('', 'f1')), null);
	assert.equal(refOf(library('')), null);
	assert.equal(refOf(kit({ id: 'ki2', kind: 'text', media_ref: null, missing: false })), null);
	assert.equal(refOf(kit({ id: 'ki3', kind: 'image', media_ref: 'up8', missing: true })), null);
	assert.equal(refOf(kit({ id: 'ki4', kind: 'image', media_ref: '', missing: false })), null);
	assert.equal(refOf(kit(undefined)), null);
	assert.equal(refOf({ origin: { kind: 'upload' } }), null);
	assert.equal(refOf(null), null);
});

test('a pick whose kind the picker has not loaded yet is still taken', () => {
	assert.deepEqual(refOf({ ...library('up1'), mediaType: null }), { kind: 'library', item_id: 'up1' });
});

test('the picks become references once each, and the others are counted as left out', () => {
	const picks = [library('up1'), history('g1', 'f1'), library('up1'), kit({ id: 'ki1', kind: 'image', media_ref: 'up1', missing: false }), library('v', 'video')];

	assert.deepEqual(refsOf(picks), {
		refs: [{ kind: 'library', item_id: 'up1' }, { kind: 'history', generation_id: 'g1', file_id: 'f1' }],
		left: 1
	});
	assert.deepEqual(refsOf(undefined), { refs: [], left: 0 });
});

test('a history image is shown from its file, without asking anything', async () => {
	const asked = [];
	const thumbnails = createThumbnails(async (id) => asked.push(id));

	assert.equal(await thumbnails.source({ kind: 'history', generation_id: 'g1', file_id: 'f/1' }), '/api/media/files/f%2F1?size=medium');
	assert.deepEqual(asked, []);
});

test('a Library image is shown from the medium thumbnail of its item, else from its file, asked once', async () => {
	const asked = [];
	const items = { up1: { thumbnail_medium: '/thumb/up1.webp', url: '/api/media/uploads/up1.png' }, up2: { url: '/api/media/uploads/up2.png' } };
	const thumbnails = createThumbnails(async (id) => {
		asked.push(id);
		return { ok: true, data: items[id] };
	});

	assert.equal(await thumbnails.source({ kind: 'library', item_id: 'up1' }), '/thumb/up1.webp');
	assert.equal(await thumbnails.source({ kind: 'library', item_id: 'up1' }), '/thumb/up1.webp');
	assert.equal(await thumbnails.source({ kind: 'library', item_id: 'up2' }), '/api/media/uploads/up2.png');
	assert.deepEqual(asked, ['up1', 'up2']);
});

test('a Library item that cannot be read has no image', async () => {
	const thumbnails = createThumbnails(async () => ({ ok: false, error: { code: 'not_found' } }));

	assert.equal(await thumbnails.source({ kind: 'library', item_id: 'gone' }), null);
	assert.equal(await thumbnails.source({ kind: 'other' }), null);
});

test('the notes after an addition tell what was left out and what was there already', () => {
	assert.deepEqual(addedNotes(0, 0), []);
	assert.deepEqual(addedNotes(1, 0), ['1 picked file is not an image and was left out']);
	assert.deepEqual(addedNotes(3, 2), ['3 picked files are not images and were left out', '2 images were already in the dataset']);
	assert.deepEqual(addedNotes(0, 1), ['1 image was already in the dataset']);
});

function fakeUrls() {
	const made = [];
	const revoked = [];
	return { made, revoked, create: (blob) => (made.push(blob), `blob:${blob}`), revoke: (url) => revoked.push(url) };
}

test('a sample is fetched once and shown through a local address', async () => {
	const asked = [];
	const urls = fakeUrls();
	const samples = createSampleImages(async (name) => (asked.push(name), { ok: true, data: `image ${name}` }), urls);

	assert.equal(await samples.source('a.png'), 'blob:image a.png');
	assert.equal(await samples.source('a.png'), 'blob:image a.png');
	assert.deepEqual(asked, ['a.png']);
	assert.deepEqual(urls.made, ['image a.png']);
});

test('a sample that cannot be fetched shows no image', async () => {
	const urls = fakeUrls();
	const samples = createSampleImages(async () => ({ ok: false, error: { code: 'sample_not_found' } }), urls);

	assert.equal(await samples.source('a.png'), null);
	assert.deepEqual(urls.made, []);
});

test('releasing the samples frees every local address made, once', async () => {
	const urls = fakeUrls();
	const samples = createSampleImages(async (name) => (name === 'gone.png' ? { ok: false } : { ok: true, data: name }), urls);
	await samples.source('a.png');
	samples.source('b.png');
	samples.source('gone.png');

	await samples.release();
	await samples.release();

	assert.deepEqual(urls.revoked, ['blob:a.png', 'blob:b.png']);
});
