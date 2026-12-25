import { test } from 'node:test';
import assert from 'node:assert/strict';
import { storedText } from './storage.js';

test('a text is kept under its prefix, read back and forgotten', () => {
	const kept = new Map();
	const storage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, text) => kept.set(key, text), removeItem: (key) => kept.delete(key) };
	const models = storedText('model:');

	models.write(storage, 'd1', 'm1');
	assert.deepEqual([...kept], [['model:d1', 'm1']]);
	assert.equal(models.read(storage, 'd1'), 'm1');
	models.forget(storage, 'd1');
	assert.equal(models.read(storage, 'd1'), null);
});

test('a browser that refuses to store does not stop the page', () => {
	const refuse = () => {
		throw new Error('denied');
	};
	const storage = { getItem: refuse, setItem: refuse, removeItem: refuse };

	assert.equal(storedText('a').read(storage, 'b'), null);
	assert.doesNotThrow(() => storedText('a').write(storage, 'b', 'c'));
	assert.doesNotThrow(() => storedText('a').forget(storage, 'b'));
});
