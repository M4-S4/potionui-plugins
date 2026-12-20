import { rounded, sampleName } from './events.js';
import { formatBytes } from './format.js';
import { resultActions } from './runs.js';

export const LOAD_TEST_POLL_MS = 3000;
const SCORE_DIGITS = 2;
const NAME_LIMIT = 64;
const UNSAFE = /[^A-Za-z0-9_-]/gu;
const SEPARATOR = '-';
const EDGE_SEPARATORS = /^-+|-+$/g;
const NAME_FIRST = 'The file name starts with the name you type.';
const NAME_ERROR = `Give the model a name of 1 to ${NAME_LIMIT} letters, digits, dashes or underscores.`;
const IN_LIBRARY = 'The LoRA is now in the model library of the app, for the owner of this run.';
const TAG_BY_HAND = 'Tag its base model by hand in the model library, so the app stops warning that the LoRA has no base model.';
const NO_FACE_MODELS = 'The server has no face models, so no identity score was computed.';
const NO_IMAGE_EMBEDDER = 'The server has no image embedder, so no likeness score was computed.';
const START_TEST = 'Test the LoRA with a short generation';
const TEST = 'Test';
const EXPORT_AND_TEST = 'Export and test';
const COMPLETED = 'completed';
const IMAGE = 'image';
const IMAGE_MIME = 'image/';
const MEDIA_FILES = '/api/media/files/';
const MEDIUM = '?size=medium';
const PART = ' · ';
const TEST_AGAIN = 'Test again';
const PENDING = 'pending';
const RUNNING = 'running';
const FAILED = 'failed';
const CANCELLED = 'cancelled';
const UNKNOWN = 'unknown';
const FOLLOWED = [PENDING, RUNNING];
const RETRIED = [COMPLETED, FAILED, CANCELLED, UNKNOWN];
const TEST_WORDS = {
	[PENDING]: 'The test generation is waiting to start.',
	[RUNNING]: 'The test generation is running.',
	completed: 'The test generation finished.',
	[FAILED]: 'The test generation failed.',
	[CANCELLED]: 'The test generation was cancelled.',
	[UNKNOWN]: 'The test generation can no longer be found.'
};
const NOTHING_TO_PURGE = 'Nothing is left to clean up.';
export const EXPORT = 'Export';
const EXPORT_ANOTHER = 'Export another checkpoint';
const ANOTHER_EXPORT = 'Another checkpoint, the merged one included, can still be exported from the full result.';
const DONE = 'done';
const MERGE_MIN = 2;
const DRAW_WORDS = 'Drawing the samples';
const REFINE_WORDS = 'Refining the score';
const DRAW_FAILED = 'The samples could not be drawn.';
const REFINE_FAILED = 'The score could not be refined.';
export const NO_SCORE = 'no score';
const HIGHEST = 'Highest score';
export const HIGHEST_SUFFIX = ' (highest score)';
const EXPORTED = 'Exported';
const REMOVED = 'Removed by the cleanup';
const MERGED = 'Merged';
const MERGED_SHORT = 'M';
const BAR_BASE = 0.25;
const MERGED_EXPORT = 'the merged checkpoint';
const MERGE = 'Merge steps';
const NO_SAMPLES = 'No samples';
const DRAW_THEM = 'No samples yet. Draw them to see this checkpoint and give it a score.';
const NONE_DRAWN = 'No samples for this checkpoint.';
const SUCCESS = 'success';
const ACCENT = 'accent';
const MUTED = 'muted';
const SUBTLE = 'subtle';
const PERCENT = 100;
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

function percent(value) {
	return rounded(Math.min(Math.max(value, 0), 1) * PERCENT);
}

function imagesText(count) {
	if (!count) return NO_SAMPLES;
	return count === 1 ? '1 image' : `${count} images`;
}

function sampleCaption(sample) {
	const prompt = Number.isInteger(sample.prompt_index) ? `Prompt ${sample.prompt_index + 1}` : '';
	return [prompt, scoreText(sample.score)].filter(Boolean).join(PART);
}

function sampleCells(checkpoint) {
	return list(checkpoint.samples)
		.filter((sample) => sampleName(sample?.path))
		.map((sample) => ({ name: sampleName(sample.path), caption: sampleCaption(sample) }));
}

function marginText(score, margin) {
	return finite(score) && finite(margin) && margin > 0 ? `± ${margin.toFixed(SCORE_DIGITS)}` : '';
}

function drawingOf(data, checkpoint) {
	return renderState(data.render).live && data.render.checkpoint_id === checkpoint.id;
}

function detailOf(facts) {
	return [
		facts.merged && { text: facts.merged, tone: MUTED },
		facts.best && { text: HIGHEST, tone: SUCCESS },
		facts.chosen && { text: EXPORTED, tone: ACCENT },
		!facts.exportable && { text: REMOVED, tone: SUBTLE },
		facts.drawing && { text: facts.refine ? REFINE_WORDS : DRAW_WORDS, tone: ACCENT },
		{ text: imagesText(facts.images), tone: MUTED }
	].filter(Boolean);
}

export function scoreBar(score, margin) {
	if (!finite(score)) return null;
	if (!finite(margin) || margin <= 0) return { fill: percent(score), band: null };
	const left = percent(score - margin);
	return { fill: percent(score), band: { left, width: rounded(percent(score + margin) - left) } };
}

function cellOf(checkpoint, index) {
	return sampleName(list(checkpoint.samples).find((sample) => sample?.prompt_index === index)?.path) || null;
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
			const images = list(checkpoint.samples).length;
			const facts = {
				merged: mergedLabel(checkpoint),
				best: score === best,
				chosen: checkpoint.id === data.chosen_checkpoint_id,
				exportable: exportable(checkpoint),
				drawing: drawingOf(data, checkpoint),
				refine: data.render?.refine === true,
				images
			};
			return {
				id: checkpoint.id,
				step: checkpoint.step,
				label: isMerged(checkpoint) ? MERGED : `Step ${checkpoint.step}`,
				merged: facts.merged,
				score: scoreText(score),
				margin: marginText(score, checkpoint.identity_margin),
				bar: scoreBar(score, checkpoint.identity_margin),
				best: facts.best,
				chosen: facts.chosen,
				exportable: facts.exportable,
				mergeable: !isMerged(checkpoint) && facts.exportable,
				drawable: facts.exportable && !images,
				refinable: facts.exportable && images > 0,
				images,
				detail: detailOf(facts),
				samples: sampleCells(checkpoint),
				cells: prompts.map((_, index) => cellOf(checkpoint, index))
			};
		})
	};
}

function spreadOf(checkpoint) {
	return finite(checkpoint.identity_margin) && checkpoint.identity_margin > 0 ? checkpoint.identity_margin : 0;
}

export function scoreBars(data, height) {
	const byId = new Map(list(data.checkpoints).map((checkpoint) => [checkpoint.id, checkpoint]));
	const rows = [...resultGrid(data).rows].sort((left, right) => Boolean(left.merged) - Boolean(right.merged) || left.step - right.step);
	const scored = rows.map((row) => byId.get(row.id)).filter((checkpoint) => finite(checkpoint.identity_score));
	if (!scored.length) return [];
	const high = Math.max(...scored.map((checkpoint) => checkpoint.identity_score + spreadOf(checkpoint)));
	const low = Math.min(...scored.map((checkpoint) => checkpoint.identity_score - spreadOf(checkpoint)));
	const base = Math.max(0, low - (high - low || high) * BAR_BASE);
	const px = (value) => Math.round((Math.min(Math.max(value, base), high) - base) / (high - base || 1) * height);
	return rows.map((row) => {
		const checkpoint = byId.get(row.id);
		const score = checkpoint.identity_score;
		const spread = spreadOf(checkpoint);
		const shown = finite(score);
		return {
			id: row.id,
			label: row.merged ? MERGED_SHORT : String(row.step),
			title: [row.label, shown ? [row.score, row.margin].filter(Boolean).join(' ') : NO_SCORE].join(PART),
			fill: shown ? px(score) : 0,
			band: shown && spread ? { bottom: px(score - spread), height: px(score + spread) - px(score - spread) } : null,
			best: row.best,
			merged: Boolean(row.merged)
		};
	});
}

export function exportName(text) {
	const name = text.replace(UNSAFE, SEPARATOR).replace(EDGE_SEPARATORS, '');
	return { name, error: name.length >= 1 && name.length <= NAME_LIMIT ? '' : NAME_ERROR };
}

export function nameHint(text) {
	const { name, error } = exportName(text);
	if (!error) return { text: `The file name starts with ${name}.`, error: false };
	return text ? { text: error, error: true } : { text: NAME_FIRST, error: false };
}

export function exportReady(run, checkpointId, name) {
	const listed = list(run.checkpoints).find((checkpoint) => checkpoint.id === checkpointId);
	return resultActions(run).export && Boolean(checkpointId) && exportable(listed) && !exportName(name).error;
}

export function exportHeading(run) {
	return run.state === DONE ? EXPORT_ANOTHER : EXPORT;
}

function subjectOf(row) {
	return row.merged ? MERGED_EXPORT : `step ${row.step}`;
}

function rowOf(run, checkpointId) {
	return resultGrid(run).rows.find((entry) => entry.id === checkpointId);
}

export function exportTitle(run, checkpointId) {
	const row = rowOf(run, checkpointId);
	if (!row) return exportHeading(run);
	return `${EXPORT} ${subjectOf(row)}`;
}

function exportedRow(run, row) {
	return Boolean(row?.chosen) && resultActions(run).loadTest && Boolean(run.output_model_id);
}

export function testAction(run, checkpointId, name) {
	const row = rowOf(run, checkpointId);
	if (!row) return { label: TEST, exportFirst: false, ready: false };
	const live = loadTestState(run.load_test).live;
	if (exportedRow(run, row)) return { label: TEST, exportFirst: false, ready: resultActions(run).export && !live };
	return { label: EXPORT_AND_TEST, exportFirst: true, ready: exportReady(run, checkpointId, name) && !live };
}

export function testView(run) {
	const loadTest = run?.load_test;
	if (!loadTest) return null;
	const row = rowOf(run, run.chosen_checkpoint_id);
	return {
		title: row ? `${TEST}${PART}${row.label}` : TEST,
		text: loadTestState(loadTest).text,
		generationId: loadTest.generation_id,
		completed: loadTest.status === COMPLETED
	};
}

function imageFile(file) {
	const type = typeof file?.file_type === 'string' ? file.file_type.toLowerCase() : '';
	return type === IMAGE || (typeof file?.mime_type === 'string' && file.mime_type.startsWith(IMAGE_MIME));
}

function fileId(value) {
	if (filled(value)) return value;
	return Number.isFinite(value) ? String(value) : null;
}

export function testImage(generation) {
	const id = fileId(list(generation?.files).find(imageFile)?.id);
	if (!id) return null;
	const href = `${MEDIA_FILES}${encodeURIComponent(id)}`;
	return { src: `${href}${MEDIUM}`, href };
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
	if (data.identity_available === true) return '';
	return data.likeness === 'image' ? NO_IMAGE_EMBEDDER : NO_FACE_MODELS;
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
	if (!render) return { live: false, text: '', failed: false, refine: false, progress: null };
	const refine = render.refine === true;
	const words = refine ? REFINE_WORDS : DRAW_WORDS;
	if (render.status === RUNNING) {
		const counted = finite(render.total) && render.total > 0 && finite(render.done);
		const text = counted ? `${words} · image ${Math.min(render.done + 1, render.total)} of ${render.total}` : `${words}…`;
		return { live: true, text, failed: false, refine, progress: counted ? percent(render.done / render.total) : null };
	}
	const failed = render.status !== DONE;
	const text = failed ? render.message || (refine ? REFINE_FAILED : DRAW_FAILED) : '';
	return { live: false, text, failed, refine, progress: null };
}

export function renderFinished(before, after) {
	return before?.status === RUNNING && after?.status === DONE && before.checkpoint_id === after.checkpoint_id;
}

function tickedSteps(run, ticked) {
	const mergeable = new Set(resultGrid(run).rows.filter((row) => row.mergeable).map((row) => row.id));
	return new Set(list(ticked).filter((id) => mergeable.has(id)));
}

export function mergeReady(run, ticked) {
	return resultActions(run).export && tickedSteps(run, ticked).size >= MERGE_MIN && !renderState(run.render).live;
}

export function mergeShown(run, ticked) {
	return tickedSteps(run, ticked).size >= MERGE_MIN;
}

export function mergeLabel(run, ticked) {
	const count = tickedSteps(run, ticked).size;
	return count >= MERGE_MIN ? `Merge ${count} steps` : MERGE;
}

export function drawReady(run, checkpointId) {
	const row = resultGrid(run).rows.find((entry) => entry.id === checkpointId);
	return resultActions(run).export && Boolean(row?.exportable) && !renderState(run.render).live;
}

function rowActions(run, row) {
	const allowed = resultActions(run).export;
	const draw = allowed && row.drawable;
	return {
		...row,
		empty: row.samples.length ? '' : draw ? DRAW_THEM : NONE_DRAWN,
		render: renderState(run.render?.checkpoint_id === row.id ? run.render : null),
		draw,
		refine: allowed && row.refinable,
		ready: drawReady(run, row.id)
	};
}

export function checkpointRows(run) {
	return resultGrid(run).rows.map((row) => rowActions(run, row));
}

export function pickedCheckpoint(run, checkpointId) {
	const { rows } = resultGrid(run);
	const row =
		rows.find((entry) => entry.id === checkpointId) ??
		rows.find((entry) => entry.chosen) ??
		rows.find((entry) => entry.best) ??
		rows.find((entry) => !entry.merged) ??
		rows[0];
	return row?.id ?? null;
}

export function pickerOptions(run) {
	return resultGrid(run).rows.map((row) => ({
		id: row.id,
		text: [row.label, row.score || NO_SCORE, row.best && HIGHEST, row.chosen && EXPORTED, !row.exportable && REMOVED].filter(Boolean).join(PART)
	}));
}
