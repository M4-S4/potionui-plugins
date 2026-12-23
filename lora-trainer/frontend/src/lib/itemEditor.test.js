import { afterEach, beforeEach, test } from 'node:test';
import assert from 'node:assert/strict';
import { createItemEditor } from './itemEditor.js';
import { ACTIVE, EXCLUDED } from './items.js';

const MESSAGE = 'Remove it?';
let asked;
let told;
let sure;

beforeEach(() => {
	asked = [];
	told = [];
	sure = true;
	globalThis.window = {
		__potionui: {
			notifications: { toast: (level, message) => told.push([level, message]) },
			confirm: async (options) => {
				asked.push(options);
				return sure;
			}
		}
	};
});

afterEach(() => {
	delete globalThis.window;
});

function editing(answer) {
	const sent = [];
	const held = { items: [{ id: 'a', state: ACTIVE }, { id: 'b', state: EXCLUDED }, { id: 'c', state: ACTIVE }] };
	const fetchRaw = async (path, init) => {
		sent.push([init.method, path, init.body && JSON.parse(init.body)]);
		const { status = 200, body } = answer(path);
		return { ok: status === 200, status, json: async () => body };
	};
	const editor = createItemEditor({ api: () => ({ fetchRaw }), read: () => held.items, write: (items) => (held.items = items), style: () => 'tags' });
	return { editor, held, sent };
}

const accepted = (data) => () => ({ body: { success: true, data } });
const refused = { status: 409, body: { detail: { error: 'busy', message: 'The dataset is in use' } } };

test('a change of an image is sent, then the answer of the server takes its place in the list', async () => {
	const answer = { id: 'b', state: ACTIVE, caption: 'new' };
	const { editor, held, sent } = editing(accepted(answer));

	assert.equal(await editor.caption(held.items[1], 'new'), true);
	assert.deepEqual(held.items.map(({ id, caption }) => [id, caption]), [['a', undefined], ['b', 'new'], ['c', undefined]]);
	await editor.vary({ id: 'b' }, ['other']);
	await editor.switchState({ id: 'b', state: ACTIVE });
	await editor.setState('b', ACTIVE);

	assert.deepEqual(sent, [
		['PATCH', '/items/b', { caption: 'new', style: 'tags' }],
		['PATCH', '/items/b', { variants: ['other'] }],
		['PATCH', '/items/b', { state: EXCLUDED }],
		['PATCH', '/items/b', { state: ACTIVE }]
	]);
	assert.deepEqual(told, []);
});

test('a change that the server refuses leaves the list as it was and says why', async () => {
	const { editor, held } = editing(() => refused);
	const before = held.items;

	assert.equal(await editor.setState('a', EXCLUDED), false);
	assert.equal(held.items, before);
	assert.deepEqual(told, [['error', 'The dataset is in use']]);
});

test('images are removed only once confirmed', async () => {
	const { editor, held, sent } = editing(accepted(null));
	sure = false;
	await editor.remove(['a'], MESSAGE);
	assert.deepEqual([held.items.length, sent.length], [3, 0]);

	sure = true;
	await editor.remove(['a', 'c'], MESSAGE);
	assert.deepEqual(held.items.map(({ id }) => id), ['b']);
	assert.deepEqual(asked.map(({ title, message, variant }) => [title, message, variant]), Array(2).fill(['Remove images', MESSAGE, 'danger']));
});

test('a removal stops at the first image the server refuses, and the ones removed before leave the list', async () => {
	const { editor, held, sent } = editing((path) => (path.endsWith('/b') ? refused : accepted(null)()));

	await editor.remove(['a', 'b', 'c'], MESSAGE);

	assert.deepEqual(held.items.map(({ id }) => id), ['b', 'c']);
	assert.deepEqual(sent.map(([, path]) => path), ['/items/a', '/items/b']);
	assert.deepEqual(told, [['error', 'The dataset is in use']]);
});
