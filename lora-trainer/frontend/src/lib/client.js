import { isObject, textOf } from './values.js';

const JSON_HEADERS = { 'Content-Type': 'application/json' };
const MODEL_PAGE = 500;
export const EVENT_PAGE = 2000;
export const SOCKET_PATH = '/ws/plugins/lora-trainer';
const UPLOAD_PATH = '/api/media/upload';
const CODE_BY_STATUS = { 401: 'unauthorized', 403: 'forbidden', 404: 'not_found' };
const FALLBACK_CODE = 'request_failed';
const REFUSED = 'The server refused the request';
const SERVER_FAILED = 'The server could not complete the request';
const NO_API = { code: 'no_api', message: 'The page has no connection to the server', status: 0 };
const NETWORK = { code: 'network_error', message: 'Could not reach the server', status: 0 };
const UNEXPECTED = { code: 'invalid_response', message: 'Unexpected response from the server' };

function statusCode(status) {
	return CODE_BY_STATUS[status] ?? FALLBACK_CODE;
}

function statusMessage(status) {
	return status >= 500 ? SERVER_FAILED : REFUSED;
}

export function normalizeError(body, status) {
	const detail = isObject(body) ? body.detail : undefined;
	if (Array.isArray(detail)) {
		const message = detail.map((entry) => textOf(entry?.msg)).filter(Boolean).join('; ');
		return { code: 'invalid_request', message: message || statusMessage(status), status };
	}
	if (typeof detail === 'string') {
		return { code: statusCode(status), message: detail || statusMessage(status), status };
	}
	const fields = isObject(detail) ? detail : isObject(body) ? body : {};
	const error = { code: textOf(fields.error) || statusCode(status), message: textOf(fields.message) || statusMessage(status), status };
	return Array.isArray(fields.items) ? { ...error, items: fields.items } : error;
}

function jsonInit(method, body) {
	return body === undefined ? { method } : { method, headers: JSON_HEADERS, body: JSON.stringify(body) };
}

async function send(fetcher, path, init) {
	if (typeof fetcher !== 'function') return { error: NO_API };
	try {
		return { response: await fetcher(path, init) };
	} catch {
		return { error: NETWORK };
	}
}

async function exchange(fetcher, path, init) {
	const { response, error } = await send(fetcher, path, init);
	if (error) return { ok: false, error };
	const payload = await response.json().catch(() => null);
	if (!response.ok) return { ok: false, error: normalizeError(payload, response.status) };
	if (!isObject(payload) || payload.success !== true) return { ok: false, error: { ...UNEXPECTED, status: response.status } };
	return { ok: true, data: payload.data ?? null };
}

async function fetchBlob(fetcher, path) {
	const { response, error } = await send(fetcher, path, { method: 'GET' });
	if (error) return { ok: false, error };
	if (!response.ok) return { ok: false, error: normalizeError(await response.json().catch(() => null), response.status) };
	return response.blob().then(
		(data) => ({ ok: true, data }),
		() => ({ ok: false, error: NETWORK })
	);
}

function plugin(api, method, path, body) {
	return exchange(api?.fetchRaw, path, jsonInit(method, body));
}

function app(api, method, path, body) {
	return exchange(api?.fetchRawFromApp, path, jsonInit(method, body));
}

const segment = (value) => encodeURIComponent(String(value));
const datasetPath = (id, rest = '') => `/datasets/${segment(id)}${rest}`;
const itemPath = (id) => `/items/${segment(id)}`;
const runPath = (id, rest = '') => `/runs/${segment(id)}${rest}`;
const samplesPath = (id, checkpointId) => runPath(id, `/checkpoints/${segment(checkpointId)}/samples`);

export const getStatus = (api) => plugin(api, 'GET', '/status');
export const listDatasets = (api) => plugin(api, 'GET', '/datasets');
export const createDataset = (api, fields) => plugin(api, 'POST', '/datasets', fields);
export const getDataset = (api, id) => plugin(api, 'GET', datasetPath(id));
export const updateDataset = (api, id, changes) => plugin(api, 'PATCH', datasetPath(id), changes);
export const deleteDataset = (api, id) => plugin(api, 'DELETE', datasetPath(id));
export const listItems = (api, id) => plugin(api, 'GET', datasetPath(id, '/items'));
export const addItems = (api, id, refs) => plugin(api, 'POST', datasetPath(id, '/items'), { refs });
export const setCaption = (api, id, caption, style) => plugin(api, 'PATCH', itemPath(id), { caption, style });
export const setVariants = (api, id, variants) => plugin(api, 'PATCH', itemPath(id), { variants });
export const setItemState = (api, id, state) => plugin(api, 'PATCH', itemPath(id), { state });
export const removeItem = (api, id) => plugin(api, 'DELETE', itemPath(id));
export const getCaptionWriter = (api) => plugin(api, 'GET', '/captions/writer');
export const getCaptionJob = (api, id) => plugin(api, 'GET', datasetPath(id, '/captions'));
export const startCaptions = (api, id, style, rewrite = false) => plugin(api, 'POST', datasetPath(id, `/captions?style=${segment(style)}${rewrite ? '&rewrite=true' : ''}`));
export const keepCaptions = (api, id) => plugin(api, 'POST', datasetPath(id, '/captions/keep'));
export const cancelCaptions = (api, id) => plugin(api, 'DELETE', datasetPath(id, '/captions'));
export const runPreflight = (api, id, plan) => plugin(api, 'POST', datasetPath(id, '/preflight'), plan);
export const listModels = (api, type, everything) =>
	app(api, 'GET', `/api/models?model_type=${segment(type)}&limit=${MODEL_PAGE}&include_tags=false${everything ? '&all_models=true' : ''}`);
export const getLibraryItem = (api, id) => app(api, 'GET', `/api/library/items/${segment(id)}`);
export const getGeneration = (api, id) => app(api, 'GET', `/api/generations/history/${segment(id)}`);

export function uploadToLibrary(api, file, onPercent, signal) {
	const body = new FormData();
	body.append('file', file, file.name);
	const onUploadProgress = (loaded, total) => {
		if (total) onPercent((loaded / total) * 100);
	};
	return exchange(api?.fetchRawFromApp, UPLOAD_PATH, { method: 'POST', body, signal, onUploadProgress });
}

export const findBaseModels = (api, modelIds, companions = {}) => plugin(api, 'POST', '/base-models', { model_ids: modelIds, ...companions });
export const findPresets = (api, id, model) => plugin(api, 'POST', datasetPath(id, '/presets'), model);
export const listSources = (api) => plugin(api, 'GET', '/sources');
export const listRuns = (api) => plugin(api, 'GET', '/runs');
export const listFinished = (api, datasetId, everything) => plugin(api, 'GET', `/finished?dataset_id=${segment(datasetId)}${everything ? '&all=true' : ''}`);
export const createRun = (api, fields) => plugin(api, 'POST', '/runs', fields);
export const getRun = (api, id) => plugin(api, 'GET', runPath(id));
export const stopRun = (api, id) => plugin(api, 'POST', runPath(id, '/stop'));
export const cancelRun = (api, id) => plugin(api, 'POST', runPath(id, '/cancel'));
export const resumeRun = (api, id, fields) => plugin(api, 'POST', runPath(id, '/resume'), fields);
export const finishRun = (api, id) => plugin(api, 'POST', runPath(id, '/finish'));
export const extendRun = (api, id, steps) => plugin(api, 'POST', runPath(id, '/extend'), { steps });
export const checkpointRun = (api, id) => plugin(api, 'POST', runPath(id, '/checkpoint'));
export const sampleRun = (api, id, fields) => plugin(api, 'POST', runPath(id, '/sample'), fields);
export const setPeriods = (api, id, fields) => plugin(api, 'POST', runPath(id, '/periods'), fields);
export const getRunEvents = (api, id, offset) => plugin(api, 'GET', runPath(id, `/events?offset=${segment(offset)}&limit=${EVENT_PAGE}`));
export const getSample = (api, id, name) => fetchBlob(api?.fetchRaw, runPath(id, `/samples/${segment(name)}`));
export const getResult = (api, id) => plugin(api, 'GET', runPath(id, '/result'));
export const getLosses = (api, id) => plugin(api, 'GET', runPath(id, '/losses'));
export const getLive = (api, id) => plugin(api, 'GET', runPath(id, '/live'));
export const getFilm = (api, id, sample) => fetchBlob(api?.fetchRaw, runPath(id, `/film?sample=${sample}`));
export const computeScores = (api, id) => plugin(api, 'POST', runPath(id, '/scores'));
export const exportRun = (api, id, checkpointId, name) => plugin(api, 'POST', runPath(id, '/export'), { checkpoint_id: checkpointId, name });
export const mergeCheckpoints = (api, id, checkpointIds) => plugin(api, 'POST', runPath(id, '/merges'), { checkpoint_ids: checkpointIds });
export const deleteCheckpoints = (api, id, checkpointIds) => plugin(api, 'POST', runPath(id, '/checkpoints/delete'), { checkpoint_ids: checkpointIds });
export const drawSamples = (api, id, checkpointId) => plugin(api, 'POST', samplesPath(id, checkpointId));
export const refineScore = (api, id, checkpointId) => plugin(api, 'POST', samplesPath(id, checkpointId), { refine: true });
export const startLoadTest = (api, id) => plugin(api, 'POST', runPath(id, '/load-test'));
export const getPurge = (api, id) => plugin(api, 'GET', runPath(id, '/purge'));
export const purgeRun = (api, id) => plugin(api, 'POST', runPath(id, '/purge'));
export const getCache = (api) => plugin(api, 'GET', '/cache');
export const clearCache = (api) => plugin(api, 'POST', '/cache/clear');
export const getSocketTicket = (api) => app(api, 'POST', '/api/auth/ws-ticket', { path: SOCKET_PATH });
