import { rounded, sampleName } from './events.js';
import { formatBytes } from './format.js';
import { resultActions } from './runs.js';

export const LOAD_TEST_POLL_MS = 3000;
const SCORE_DIGITS = 2;
const NAME_LIMIT = 64;
const UNSAFE = /[^A-Za-z0-9_-]/gu;
const SEPARATOR = '-';
const EDGE_SEPARATORS = /^-+|-+$/g;
const NAME_ERROR = `Give the model a name of 1 to ${NAME_LIMIT} letters, digits, dashes or underscores.`;
const IN_LIBRARY = 'The LoRA is now in the model library of the app, for the owner of this run.';
const TAG_BY_HAND = 'Tag its base model by hand in the model library, so the app stops warning that the LoRA has no base model.';
const NO_FACE_MODELS = 'The server has no face models, so no identity score was computed.';
const START_TEST = 'Test the LoRA with a short generation';
const TEST_AGAIN = 'Test again';
const PENDING = 'pending';
const RUNNING = 'running';
const FAILED = 'failed';
const CANCELLED = 'cancelled';
const UNKNOWN = 'unknown';
const FOLLOWED = [PENDING, RUNNING];
const RETRIED = [FAILED, CANCELLED, UNKNOWN];
const TEST_WORDS = {
	[PENDING]: 'The test generation is waiting to start.',
	[RUNNING]: 'The test generation is running.',
	completed: 'The test generation finished.',
	[FAILED]: 'The test generation failed.',
	[CANCELLED]: 'The test generation was cancelled.',
	[UNKNOWN]: 'The test generation can no longer be found.'
};
const NOTHING_TO_PURGE = 'Nothing is left to clean up.';
const EXPORT = 'Export';
const EXPORT_ANOTHER = 'Export another checkpoint';
const ANOTHER_EXPORT = 'Another checkpoint, the merged one included, can still be exported from the full result.';
const DONE = 'done';
const MERGE_MIN = 2;
const DRAWING = 'Drawing the samples…';
const DRAW_FAILED = 'The samples could not be drawn.';
const GOES = 'the optimizer states and the caches';
const STAYS = 'the samples and the journal';

function list(value) {
	return Array.isArray(value) ? value : [];
}

function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

function finite(value) {
	return typeof value === 'number' && Number.isFinite(value);
}

function cellOf(checkpoint, index) {
	return sampleName(list(checkpoint.samples).find((sample) => sample.prompt_index === index)?.path) || null;
}

function exportable(checkpoint) {
	return checkpoint?.exportable !== false;
}

function isMerged(checkpoint) {
	return Array.isArray(checkpoint.merged_steps);
}

function mergedLabel(checkpoint) {
	if (!isMerged(checkpoint)) return '';
	return checkpoint.merged_steps.length ? `Mean of steps ${checkpoint.merged_steps.join(', ')}` : 'Mean of the last checkpoints';
}

function scoreText(score) {
	return finite(score) ? score.toFixed(SCORE_DIGITS) : '';
}

export function resultGrid(data) {
	const prompts = list(data.config?.samples?.prompts);
	const checkpoints = [...list(data.checkpoints)].sort((left, right) => isMerged(right) - isMerged(left) || right.step - left.step);
	const best = Math.max(...checkpoints.map((checkpoint) => checkpoint.identity_score).filter(finite));
	return {
		prompts,
		rows: checkpoints.map((checkpoint) => {
			const score = checkpoint.identity_score;
			return {
				id: checkpoint.id,
				step: checkpoint.step,
				merged: mergedLabel(checkpoint),
				score: scoreText(score),
				best: score === best,
				chosen: checkpoint.id === data.chosen_checkpoint_id,
				exportable: exportable(checkpoint),
				mergeable: !isMerged(checkpoint) && exportable(checkpoint),
				drawable: exportable(checkpoint) && !list(checkpoint.samples).length,
				cells: prompts.map((_, index) => cellOf(checkpoint, index))
			};
		})
	};
}

export function likenessCurve(data, width, height) {
	const scored = list(data.checkpoints)
		.filter((checkpoint) => !isMerged(checkpoint) && finite(checkpoint.identity_score))
		.sort((left, right) => left.step - right.step);
	if (!scored.length) return { points: [], path: '', best: null };
	const scores = scored.map((checkpoint) => checkpoint.identity_score);
	const [low, high] = [Math.min(...scores), Math.max(...scores)];
	const [first, last] = [scored[0].step, scored.at(-1).step];
	const x = (step) => (last === first ? width / 2 : rounded(((step - first) / (last - first)) * width));
	const y = (score) => (high === low ? height / 2 : rounded(((high - score) / (high - low)) * height));
	const points = scored.map((checkpoint) => ({
		step: checkpoint.step,
		score: scoreText(checkpoint.identity_score),
		x: x(checkpoint.step),
		y: y(checkpoint.identity_score),
		best: checkpoint.identity_score === high
	}));
	const top = points.findLast((point) => point.best);
	return {
		points,
		path: points.map((point, index) => `${index ? 'L' : 'M'}${point.x},${point.y}`).join(''),
		best: { step: top.step, score: top.score }
	};
}

export function exportName(text) {
	const name = text.replace(UNSAFE, SEPARATOR).replace(EDGE_SEPARATORS, '');
	return { name, error: name.length >= 1 && name.length <= NAME_LIMIT ? '' : NAME_ERROR };
}

export function exportReady(run, checkpointId, name) {
	const listed = list(run.checkpoints).find((checkpoint) => checkpoint.id === checkpointId);
	return resultActions(run).export && Boolean(checkpointId) && exportable(listed) && !exportName(name).error;
}

export function exportHeading(run) {
	return run.state === DONE ? EXPORT_ANOTHER : EXPORT;
}

export function anotherExportNote(run) {
	const others = list(run.checkpoints).filter((checkpoint) => checkpoint.id !== run.chosen_checkpoint_id && exportable(checkpoint));
	return run.state === DONE && others.length ? ANOTHER_EXPORT : '';
}

export function exportNotes(exported) {
	const notes = filled(exported?.file) ? [`Saved as ${exported.file}.`, IN_LIBRARY] : [IN_LIBRARY];
	return exported?.base_model_tagged === true ? notes : [...notes, TAG_BY_HAND];
}

export function scoreNote(data) {
	return data.identity_available === true ? '' : NO_FACE_MODELS;
}

export function loadTestState(loadTest) {
	if (!loadTest) return { text: '', action: START_TEST, live: false };
	const { status } = loadTest;
	return { text: TEST_WORDS[status] ?? status, action: RETRIED.includes(status) ? TEST_AGAIN : '', live: FOLLOWED.includes(status) };
}

export function purgeEstimate(data) {
	const size = formatBytes(data.bytes);
	const ready = size !== '' && data.bytes > 0;
	return { size, text: ready ? `Cleaning up frees ${size}.` : NOTHING_TO_PURGE, ready };
}

export function purgeConfirm(run, size) {
	const message = filled(run.chosen_checkpoint_id)
		? `Goes: the checkpoints that were not chosen, ${GOES}. Stays: the chosen LoRA, ${STAYS}.`
		: `Goes: the checkpoints, ${GOES}. Stays: ${STAYS}.`;
	return { title: 'Clean up run', message: `Free ${size}? ${message}`, variant: 'danger', confirmLabel: 'Clean up' };
}

export function freedNote(data) {
	return `Freed ${formatBytes(data.bytes)}.`;
}

export function renderState(render) {
	if (!render) return { live: false, text: '', failed: false };
	const live = render.status === RUNNING;
	if (live) return { live, text: finite(render.total) && render.total > 0 ? `Drawing the samples ${render.done} / ${render.total}…` : DRAWING, failed: false };
	const failed = render.status !== DONE;
	return { live, text: failed ? render.message || DRAW_FAILED : '', failed };
}

export function renderFinished(before, after) {
	return before?.status === RUNNING && after?.status === DONE && before.checkpoint_id === after.checkpoint_id;
}

export function mergeReady(run, picked) {
	const mergeable = new Set(resultGrid(run).rows.filter((row) => row.mergeable).map((row) => row.id));
	const chosen = new Set(list(picked).filter((id) => mergeable.has(id)));
	return resultActions(run).export && chosen.size >= MERGE_MIN && !renderState(run.render).live;
}

export function drawReady(run, checkpointId) {
	const row = resultGrid(run).rows.find((entry) => entry.id === checkpointId);
	return resultActions(run).export && Boolean(row?.exportable) && !renderState(run.render).live;
}
