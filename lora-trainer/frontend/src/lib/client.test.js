import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	addItems,
	cancelCaptions,
	createDataset,
	deleteDataset,
	getCaptionJob,
	getCaptionWriter,
	getDataset,
	getLibraryItem,
	getStatus,
	listDatasets,
	listItems,
	listModels,
	normalizeError,
	removeItem,
	renameDataset,
	runPreflight,
	setCaption,
	setItemState,
	startCaptions
} from './client.js';

function reply(body, status = 200) {
	return new Response(body === undefined ? '' : JSON.stringify(body), { status });
}

function fakeApi(answer = () => reply({ success: true, data: { fine: true } })) {
	const calls = [];
	const record = (scope) => async (path, init) => {
		calls.push({ scope, path, method: init.method, headers: init.headers, body: init.body === undefined ? undefined : JSON.parse(init.body) });
		return answer(path, init);
	};
	return { calls, fetchRaw: record('plugin'), fetchRawFromApp: record('app') };
}

const ROUTES = [
	['getStatus', () => getStatus, [], 'plugin', 'GET', '/status', undefined],
	['listDatasets', () => listDatasets, [], 'plugin', 'GET', '/datasets', undefined],
	['createDataset', () => createDataset, [{ name: 'Ann', recipe: 'character' }], 'plugin', 'POST', '/datasets', { name: 'Ann', recipe: 'character' }],
	['getDataset', () => getDataset, ['d 1'], 'plugin', 'GET', '/datasets/d%201', undefined],
	['renameDataset', () => renameDataset, ['d/1', 'New'], 'plugin', 'PATCH', '/datasets/d%2F1', { name: 'New' }],
	['deleteDataset', () => deleteDataset, ['d1'], 'plugin', 'DELETE', '/datasets/d1', undefined],
	['listItems', () => listItems, ['d1'], 'plugin', 'GET', '/datasets/d1/items', undefined],
	['addItems', () => addItems, ['d1', [{ kind: 'library', item_id: 'u1' }]], 'plugin', 'POST', '/datasets/d1/items', { refs: [{ kind: 'library', item_id: 'u1' }] }],
	['setCaption', () => setCaption, ['i?1', 'a smile'], 'plugin', 'PATCH', '/items/i%3F1', { caption: 'a smile' }],
	['setItemState', () => setItemState, ['i1', 'excluded'], 'plugin', 'PATCH', '/items/i1', { state: 'excluded' }],
	['removeItem', () => removeItem, ['i1'], 'plugin', 'DELETE', '/items/i1', undefined],
	['getCaptionWriter', () => getCaptionWriter, [], 'plugin', 'GET', '/captions/writer', undefined],
	['getCaptionJob', () => getCaptionJob, ['d1'], 'plugin', 'GET', '/datasets/d1/captions', undefined],
	['startCaptions', () => startCaptions, ['d1'], 'plugin', 'POST', '/datasets/d1/captions', undefined],
	['cancelCaptions', () => cancelCaptions, ['d1'], 'plugin', 'DELETE', '/datasets/d1/captions', undefined],
	['runPreflight', () => runPreflight, ['d1', { models: { vae: 'v' } }], 'plugin', 'POST', '/datasets/d1/preflight', { models: { vae: 'v' } }],
	['listModels', () => listModels, ['text encoder'], 'app', 'GET', '/api/models?model_type=text%20encoder&limit=500&include_tags=false', undefined],
	['getLibraryItem', () => getLibraryItem, ['u/1'], 'app', 'GET', '/api/library/items/u%2F1', undefined]
];

for (const [name, call, args, scope, method, path, body] of ROUTES) {
	test(`${name} sends ${method} ${path} and unwraps the data`, async () => {
		const api = fakeApi();

		const result = await call()(api, ...args);

		assert.deepEqual(api.calls.map(({ scope, path, method, body }) => ({ scope, path, method, body })), [{ scope, path, method, body }]);
		assert.deepEqual(result, { ok: true, data: { fine: true } });
	});
}

test('a JSON body goes with its content type, a request without one sends no header', async () => {
	const api = fakeApi();

	await setCaption(api, 'i1', 'x');
	await startCaptions(api, 'd1');

	assert.deepEqual(api.calls[0].headers, { 'Content-Type': 'application/json' });
	assert.equal(api.calls[1].headers, undefined);
});

test('an answer without data, as after a delete, gives null data', async () => {
	const api = fakeApi(() => reply({ success: true }));

	assert.deepEqual(await deleteDataset(api, 'd1'), { ok: true, data: null });
});

test('a refusal of the plugin keeps its code, its message and the status', async () => {
	const api = fakeApi(() => reply({ detail: { success: false, error: 'name_taken', message: 'You already have a dataset with this name' } }, 409));

	const result = await createDataset(api, {});

	assert.deepEqual(result, { ok: false, error: { code: 'name_taken', message: 'You already have a dataset with this name', status: 409 } });
});

test('an error envelope of the core, outside detail, is read the same way', () => {
	assert.deepEqual(normalizeError({ success: false, error: 'not_found', message: 'Item not found' }, 404), {
		code: 'not_found',
		message: 'Item not found',
		status: 404
	});
});

test('a plain detail text becomes the message, with a code from the status', () => {
	assert.deepEqual(normalizeError({ detail: 'Not authenticated' }, 401), { code: 'unauthorized', message: 'Not authenticated', status: 401 });
	assert.deepEqual(normalizeError({ detail: 'Nope' }, 403), { code: 'forbidden', message: 'Nope', status: 403 });
	assert.deepEqual(normalizeError({ detail: 'Gone' }, 404), { code: 'not_found', message: 'Gone', status: 404 });
});

test('a validation error lists the messages of its fields', () => {
	const body = { detail: [{ msg: 'Field required' }, { loc: ['body'] }, { msg: 'Input should be a valid string' }] };

	assert.deepEqual(normalizeError(body, 422), {
		code: 'invalid_request',
		message: 'Field required; Input should be a valid string',
		status: 422
	});
	assert.deepEqual(normalizeError({ detail: [{ loc: ['body'] }] }, 422), { code: 'invalid_request', message: 'The server refused the request', status: 422 });
});

test('a body that says nothing gives a message from the status', () => {
	assert.deepEqual(normalizeError(null, 500), { code: 'request_failed', message: 'The server could not complete the request', status: 500 });
	assert.deepEqual(normalizeError({ detail: { error: 'x' } }, 409), { code: 'x', message: 'The server refused the request', status: 409 });
	assert.deepEqual(normalizeError({ detail: '' }, 400), { code: 'request_failed', message: 'The server refused the request', status: 400 });
});

test('a body that is not JSON on an error status still gives a refusal', async () => {
	const api = fakeApi(() => new Response('<html>bad gateway</html>', { status: 502 }));

	assert.deepEqual(await listDatasets(api), {
		ok: false,
		error: { code: 'request_failed', message: 'The server could not complete the request', status: 502 }
	});
});

test('a successful status without the success envelope is an unexpected answer', async () => {
	const api = fakeApi(() => reply({ data: [] }));

	assert.deepEqual(await listDatasets(api), {
		ok: false,
		error: { code: 'invalid_response', message: 'Unexpected response from the server', status: 200 }
	});
});

test('a network failure gives a refusal with no status', async () => {
	const api = fakeApi(() => {
		throw new TypeError('Failed to fetch');
	});

	assert.deepEqual(await getStatus(api), { ok: false, error: { code: 'network_error', message: 'Could not reach the server', status: 0 } });
});

test('a page without its client says so instead of throwing', async () => {
	const missing = { code: 'no_api', message: 'The page has no connection to the server', status: 0 };

	assert.deepEqual(await getStatus(undefined), { ok: false, error: missing });
	assert.deepEqual(await getLibraryItem({ fetchRaw: async () => reply({}) }, 'u1'), { ok: false, error: missing });
});
