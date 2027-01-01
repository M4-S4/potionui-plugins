import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	EVENT_PAGE,
	SOCKET_PATH,
	addItems,
	cancelCaptions,
	cancelRun,
	checkpointRun,
	computeScores,
	exportRun,
	createDataset,
	createRun,
	deleteDataset,
	getCaptionJob,
	getCaptionWriter,
	getDataset,
	getLibraryItem,
	getGeneration,
	clearCache,
	getCache,
	getFilm,
	getLive,
	getLosses,
	listFinished,
	getPurge,
	getResult,
	getRun,
	getRunEvents,
	getSample,
	getSocketTicket,
	getStatus,
	findBaseModels,
	findPresets,
	listDatasets,
	listItems,
	listModels,
	listRuns,
	normalizeError,
	purgeRun,
	removeItem,
	resumeRun,
	finishRun,
	runPreflight,
	sampleRun,
	setPeriods,
	setCaption,
	setItemState,
	setVariants,
	startCaptions,
	keepCaptions,
	startLoadTest,
	deleteCheckpoints,
	mergeCheckpoints,
	drawSamples,
	refineScore,
	stopRun,
	updateDataset,
	uploadToLibrary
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
	['updateDataset', () => updateDataset, ['d/1', { name: 'New' }], 'plugin', 'PATCH', '/datasets/d%2F1', { name: 'New' }],
	['deleteDataset', () => deleteDataset, ['d1'], 'plugin', 'DELETE', '/datasets/d1', undefined],
	['listItems', () => listItems, ['d1'], 'plugin', 'GET', '/datasets/d1/items', undefined],
	['addItems', () => addItems, ['d1', [{ kind: 'library', item_id: 'u1' }]], 'plugin', 'POST', '/datasets/d1/items', { refs: [{ kind: 'library', item_id: 'u1' }] }],
	['setCaption', () => setCaption, ['i?1', 'a smile', 'tags'], 'plugin', 'PATCH', '/items/i%3F1', { caption: 'a smile', style: 'tags' }],
	['setVariants', () => setVariants, ['i1', ['sitting']], 'plugin', 'PATCH', '/items/i1', { variants: ['sitting'] }],
	['setItemState', () => setItemState, ['i1', 'excluded'], 'plugin', 'PATCH', '/items/i1', { state: 'excluded' }],
	['removeItem', () => removeItem, ['i1'], 'plugin', 'DELETE', '/items/i1', undefined],
	['getCaptionWriter', () => getCaptionWriter, [], 'plugin', 'GET', '/captions/writer', undefined],
	['getCaptionJob', () => getCaptionJob, ['d1'], 'plugin', 'GET', '/datasets/d1/captions', undefined],
	['startCaptions', () => startCaptions, ['d1', 'tags'], 'plugin', 'POST', '/datasets/d1/captions?style=tags', undefined],
	['startCaptions again', () => startCaptions, ['d1', 'tags', true], 'plugin', 'POST', '/datasets/d1/captions?style=tags&rewrite=true', undefined],
	['keepCaptions', () => keepCaptions, ['d1'], 'plugin', 'POST', '/datasets/d1/captions/keep', undefined],
	['cancelCaptions', () => cancelCaptions, ['d1'], 'plugin', 'DELETE', '/datasets/d1/captions', undefined],
	['runPreflight', () => runPreflight, ['d1', { models: { vae: 'v' } }], 'plugin', 'POST', '/datasets/d1/preflight', { models: { vae: 'v' } }],
	['listModels', () => listModels, ['text encoder'], 'app', 'GET', '/api/models?model_type=text%20encoder&limit=500&include_tags=false', undefined],
	['listModels for an admin', () => listModels, ['vae', true], 'app', 'GET', '/api/models?model_type=vae&limit=500&include_tags=false&all_models=true', undefined],
	['listModels for a user', () => listModels, ['vae', false], 'app', 'GET', '/api/models?model_type=vae&limit=500&include_tags=false', undefined],
	['getLibraryItem', () => getLibraryItem, ['u/1'], 'app', 'GET', '/api/library/items/u%2F1', undefined],
	['getGeneration', () => getGeneration, ['g/1'], 'app', 'GET', '/api/generations/history/g%2F1', undefined],
	['findPresets', () => findPresets, ['d 1', { family: 'moss_image', memory_preset: null }], 'plugin', 'POST', '/datasets/d%201/presets', { family: 'moss_image', memory_preset: null }],
	['findBaseModels', () => findBaseModels, [['m1', 'm2']], 'plugin', 'POST', '/base-models', { model_ids: ['m1', 'm2'] }],
	['findBaseModels with the encoders and VAEs to compare', () => findBaseModels, [['m1'], { text_encoder_ids: ['t1'], vae_ids: ['v1', 'v2'] }], 'plugin', 'POST', '/base-models', { model_ids: ['m1'], text_encoder_ids: ['t1'], vae_ids: ['v1', 'v2'] }],
	['listRuns', () => listRuns, [], 'plugin', 'GET', '/runs', undefined],
	['createRun', () => createRun, [{ dataset_id: 'd1' }], 'plugin', 'POST', '/runs', { dataset_id: 'd1' }],
	['getRun', () => getRun, ['r 1'], 'plugin', 'GET', '/runs/r%201', undefined],
	['stopRun', () => stopRun, ['r/1'], 'plugin', 'POST', '/runs/r%2F1/stop', undefined],
	['cancelRun', () => cancelRun, ['r1'], 'plugin', 'POST', '/runs/r1/cancel', undefined],
	['resumeRun', () => resumeRun, ['r1'], 'plugin', 'POST', '/runs/r1/resume', undefined],
	['resumeRun with a learning rate', () => resumeRun, ['r1', { learning_rate: 0.0002 }], 'plugin', 'POST', '/runs/r1/resume', { learning_rate: 0.0002 }],
	['finishRun', () => finishRun, ['r/1'], 'plugin', 'POST', '/runs/r%2F1/finish', undefined],
	['checkpointRun', () => checkpointRun, ['r/1'], 'plugin', 'POST', '/runs/r%2F1/checkpoint', undefined],
	['sampleRun', () => sampleRun, ['r 1', { prompt: 'zxq' }], 'plugin', 'POST', '/runs/r%201/sample', { prompt: 'zxq' }],
	['setPeriods', () => setPeriods, ['r1', { sample_every: 0 }], 'plugin', 'POST', '/runs/r1/periods', { sample_every: 0 }],
	['getRunEvents', () => getRunEvents, ['r1', 120], 'plugin', 'GET', '/runs/r1/events?offset=120&limit=2000', undefined],
	['listFinished', () => listFinished, ['d/1', false], 'plugin', 'GET', '/finished?dataset_id=d%2F1', undefined],
	['listFinished', () => listFinished, ['d/1', true], 'plugin', 'GET', '/finished?dataset_id=d%2F1&all=true', undefined],
	['getLive', () => getLive, ['r/1'], 'plugin', 'GET', '/runs/r%2F1/live', undefined],
	['getLosses', () => getLosses, ['r/1'], 'plugin', 'GET', '/runs/r%2F1/losses', undefined],
	['getResult', () => getResult, ['r/1'], 'plugin', 'GET', '/runs/r%2F1/result', undefined],
	['computeScores', () => computeScores, ['r 1'], 'plugin', 'POST', '/runs/r%201/scores', undefined],
	['exportRun', () => exportRun, ['r?1', 'c1', 'Ann v2'], 'plugin', 'POST', '/runs/r%3F1/export', { checkpoint_id: 'c1', name: 'Ann v2' }],
	['deleteCheckpoints', () => deleteCheckpoints, ['r/1', ['c1', 'c2']], 'plugin', 'POST', '/runs/r%2F1/checkpoints/delete', { checkpoint_ids: ['c1', 'c2'] }],
	['mergeCheckpoints', () => mergeCheckpoints, ['r/1', ['c1', 'c2']], 'plugin', 'POST', '/runs/r%2F1/merges', { checkpoint_ids: ['c1', 'c2'] }],
	['drawSamples', () => drawSamples, ['r/1', 'c/2'], 'plugin', 'POST', '/runs/r%2F1/checkpoints/c%2F2/samples', undefined],
	['refineScore', () => refineScore, ['r/1', 'c/2'], 'plugin', 'POST', '/runs/r%2F1/checkpoints/c%2F2/samples', { refine: true }],
	['startLoadTest', () => startLoadTest, ['r#1'], 'plugin', 'POST', '/runs/r%231/load-test', undefined],
	['getPurge', () => getPurge, ['r/1'], 'plugin', 'GET', '/runs/r%2F1/purge', undefined],
	['getCache', () => getCache, [], 'plugin', 'GET', '/cache', undefined],
	['clearCache', () => clearCache, [], 'plugin', 'POST', '/cache/clear', undefined],
	['purgeRun', () => purgeRun, ['r/1'], 'plugin', 'POST', '/runs/r%2F1/purge', undefined],
	['getSocketTicket', () => getSocketTicket, [], 'app', 'POST', '/api/auth/ws-ticket', { path: '/ws/plugins/lora-trainer' }]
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
	await startCaptions(api, 'd1', 'prose');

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

test('refining the score of a checkpoint without samples gives the refusal of the server', async () => {
	const message = 'Draw the samples of this checkpoint before refining its score.';
	const api = fakeApi(() => reply({ detail: { success: false, error: 'no_samples_yet', message } }, 409));

	const result = await refineScore(api, 'r1', 'c1');

	assert.deepEqual(result, { ok: false, error: { code: 'no_samples_yet', message, status: 409 } });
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

test('a refusal that lists its items keeps them, as the findings of a refused launch', () => {
	const items = [{ code: 'too_few_images', severity: 'blocking', message: 'Add images' }];

	assert.deepEqual(normalizeError({ detail: { error: 'preflight_failed', message: 'See the findings.', items } }, 400), {
		code: 'preflight_failed',
		message: 'See the findings.',
		status: 400,
		items
	});
	assert.equal('items' in normalizeError({ detail: { error: 'x', items: 'rank' } }, 400), false);
});

test('events are read by pages of the largest size the server gives, and the socket is the one of the plugin', () => {
	assert.equal(EVENT_PAGE, 2000);
	assert.equal(SOCKET_PATH, '/ws/plugins/lora-trainer');
});

test('a sample is fetched with the authentication of the page and comes back as its image', async () => {
	const api = fakeApi(() => new Response('png bytes', { status: 200 }));

	const result = await getSample(api, 'r/1', '000120-0.png');

	assert.deepEqual(api.calls.map(({ scope, path, method }) => ({ scope, path, method })), [{ scope: 'plugin', path: '/runs/r%2F1/samples/000120-0.png', method: 'GET' }]);
	assert.equal(result.ok, true);
	assert.equal(await result.data.text(), 'png bytes');

	await getSample(api, 'r1', 'a b#1.png');

	assert.equal(api.calls.at(-1).path, '/runs/r1/samples/a%20b%231.png');
});

test('a sample that cannot be read gives the refusal of the server, or a network failure', async () => {
	const missing = fakeApi(() => reply({ detail: { success: false, error: 'sample_not_found', message: 'This sample does not exist.' } }, 404));
	const broken = { fetchRaw: async () => ({ ok: true, blob: async () => { throw new TypeError('lost'); } }) };
	const offline = fakeApi(() => {
		throw new TypeError('Failed to fetch');
	});

	const mute = fakeApi(() => new Response('<html>', { status: 502 }));

	assert.deepEqual(await getSample(mute, 'r1', 'x.png'), { ok: false, error: { code: 'request_failed', message: 'The server could not complete the request', status: 502 } });
	assert.deepEqual(await getSample(missing, 'r1', 'x.png'), { ok: false, error: { code: 'sample_not_found', message: 'This sample does not exist.', status: 404 } });
	assert.deepEqual(await getSample(broken, 'r1', 'x.png'), { ok: false, error: { code: 'network_error', message: 'Could not reach the server', status: 0 } });
	assert.deepEqual(await getSample(offline, 'r1', 'x.png'), { ok: false, error: { code: 'network_error', message: 'Could not reach the server', status: 0 } });
	assert.deepEqual(await getSample(undefined, 'r1', 'x.png'), { ok: false, error: { code: 'no_api', message: 'The page has no connection to the server', status: 0 } });
});

function uploadApi(answer) {
	const calls = [];
	return {
		calls,
		fetchRaw: async () => {
			throw new Error('an upload goes to the app');
		},
		fetchRawFromApp: async (path, init) => {
			calls.push({ path, init });
			return answer(init);
		}
	};
}

test('an upload posts the file as the multipart field file to the media route of the app and unwraps the stored item', async () => {
	const api = uploadApi(() => reply({ success: true, data: { id: 'u1', filename: 'x.png' } }));
	const file = new File(['png'], 'me.png', { type: 'image/png' });
	const controller = new AbortController();

	const result = await uploadToLibrary(api, file, () => {}, controller.signal);

	assert.equal(api.calls.length, 1);
	const [{ path, init }] = api.calls;
	assert.equal(path, '/api/media/upload');
	assert.equal(init.method, 'POST');
	assert.equal(init.headers, undefined);
	assert.equal(init.signal, controller.signal);
	assert.ok(init.body instanceof FormData);
	assert.deepEqual([...init.body.keys()], ['file']);
	assert.equal(init.body.get('file').name, 'me.png');
	assert.equal(await init.body.get('file').text(), 'png');
	assert.deepEqual(result, { ok: true, data: { id: 'u1', filename: 'x.png' } });
});

test('upload progress is handed on as a percent, and an unknown total says nothing', async () => {
	const seen = [];
	const api = uploadApi((init) => {
		init.onUploadProgress(25, 100);
		init.onUploadProgress(10, 0);
		init.onUploadProgress(100, 100);
		return reply({ success: true, data: { id: 'u1' } });
	});

	await uploadToLibrary(api, new File(['x'], 'a.png'), (percent) => seen.push(percent));

	assert.deepEqual(seen, [25, 100]);
});

test('an upload the core refuses gives its sentence', async () => {
	const api = uploadApi(() => reply({ detail: { success: false, error: 'upload_failed', message: 'File type not allowed' } }, 400));

	const result = await uploadToLibrary(api, new File(['x'], 'a.exe'), () => {});

	assert.deepEqual(result, { ok: false, error: { code: 'upload_failed', message: 'File type not allowed', status: 400 } });
});

test('an upload that cannot reach the server, or a page without the app connection, says so', async () => {
	const down = uploadApi(() => {
		throw new TypeError('failed');
	});

	assert.deepEqual(await uploadToLibrary(down, new File(['x'], 'a.png'), () => {}), {
		ok: false,
		error: { code: 'network_error', message: 'Could not reach the server', status: 0 }
	});
	assert.deepEqual(await uploadToLibrary({}, new File(['x'], 'a.png'), () => {}), {
		ok: false,
		error: { code: 'no_api', message: 'The page has no connection to the server', status: 0 }
	});
});
