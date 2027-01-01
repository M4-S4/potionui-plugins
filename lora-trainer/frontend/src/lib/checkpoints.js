import { sampleName } from './events.js';
import { DRAW_WORDS, REFINE_WORDS, renderState } from './renders.js';
import { resultActions } from './runs.js';
import { PART, above, counted, list, percentOf, rounded } from './values.js';

const SCORE_DIGITS = 2;
export const NO_SCORE = 'no score';
export const HIGHEST = 'Highest score';
const EXPORTED = 'Exported';
const REMOVED = 'Deleted';
const MERGED = 'Merged';
const MERGED_SHORT = 'M';
const BAR_BASE = 0.25;
const NO_SAMPLES = 'No samples';
const DRAW_THEM = 'No samples yet. Draw them to see this checkpoint and give it a score.';
const NONE_DRAWN = 'No samples for this checkpoint.';
const NO_FACE_MODELS = 'The server has no face models, so no identity score was computed.';
const NO_IMAGE_EMBEDDER = 'The server has no image embedder, so no likeness score was computed.';
const NO_CUTTER = 'The background removal model that cut the subjects out for this score is no longer on the server, so no new score was computed.';
const WHOLE_IMAGES = 'This score compares whole images, so a copied setting raises it too: the server had no background removal model (BiRefNet) when it was computed.';
const NO_VERDICT = 'The samples were not judged, or not all of them.';
const NO_PEOPLE = 'The server has no face models, so the people of the dataset were not looked for in the samples.';
const COMPARED = 'Score = likeness of the samples to the dataset.';
const JUDGED = 'Score = share of the samples where a language model that sees images finds the pose of the dataset. It is an estimate: check the images too.';
const JUDGE = 'judge';
const SUCCESS = 'success';
const ACCENT = 'accent';
const MUTED = 'muted';
const SUBTLE = 'subtle';

export function scoreText(score) {
	return Number.isFinite(score) ? score.toFixed(SCORE_DIGITS) : '';
}

function marginText(score, margin) {
	return Number.isFinite(score) && above(margin) ? `± ${margin.toFixed(SCORE_DIGITS)}` : '';
}

function sampleCaption(sample, prompts) {
	const place = Number.isInteger(sample.prompt_index) ? [...new Set(prompts)].indexOf(prompts[sample.prompt_index]) + 1 : 0;
	const prompt = place ? `Prompt ${place}` : '';
	return [prompt, scoreText(sample.score)].filter(Boolean).join(PART);
}

function sampleCells(checkpoint, prompts) {
	return list(checkpoint.samples)
		.map((sample) => ({ sample, name: sampleName(sample?.path) }))
		.filter(({ name }) => name)
		.map(({ sample, name }) => ({ name, caption: sampleCaption(sample, prompts) }));
}

export function scoreBar(score, margin) {
	if (!Number.isFinite(score)) return null;
	if (!above(margin)) return { fill: percentOf(score), band: null };
	const left = percentOf(score - margin);
	return { fill: percentOf(score), band: { left, width: rounded(percentOf(score + margin) - left) } };
}

function peopleText(leak) {
	return Number.isFinite(leak) ? `People ${scoreText(leak)}` : '';
}

export function peopleNote(run) {
	if (!list(run.checkpoints).some(({ person_leak: leak }) => Number.isFinite(leak))) return '';
	const before = scoreText(run.person_leak_before);
	const start = before ? `, ${before} before training` : '';
	return `People = how much the faces of the samples look like those of the dataset, 1 at most${start}. Lower is better: a high value means that the LoRA learnt the people too.`;
}

export function scoreMeaning(run) {
	return run.likeness === JUDGE ? JUDGED : COMPARED;
}

function isMerged(checkpoint) {
	return Array.isArray(checkpoint.merged_steps);
}

function mergedLabel(checkpoint) {
	if (!isMerged(checkpoint)) return '';
	return checkpoint.merged_steps.length ? `Mean of steps ${checkpoint.merged_steps.join(', ')}` : 'Mean of the last checkpoints';
}

function detailOf(row, render) {
	return [
		row.merged && { text: row.merged, tone: MUTED },
		row.best && { text: HIGHEST, tone: SUCCESS },
		row.chosen && { text: EXPORTED, tone: ACCENT },
		!row.exportable && { text: REMOVED, tone: SUBTLE },
		render.live && { text: render.refine ? REFINE_WORDS : DRAW_WORDS, tone: ACCENT },
		{ text: row.images ? counted(row.images, 'image', 'images') : NO_SAMPLES, tone: MUTED },
		row.people && { text: row.people, tone: MUTED }
	].filter(Boolean);
}

function renderOf(run, checkpointId) {
	return renderState(run.render?.checkpoint_id === checkpointId ? run.render : null);
}

export function resultGrid(run) {
	const prompts = list(run.config?.samples?.prompts);
	const checkpoints = [...list(run.checkpoints)].sort((left, right) => isMerged(right) - isMerged(left) || right.step - left.step);
	const best = Math.max(...checkpoints.map((checkpoint) => checkpoint.identity_score).filter(Number.isFinite));
	const rows = checkpoints.map((checkpoint) => {
		const { id, step, identity_score: score, identity_margin: margin } = checkpoint;
		const images = list(checkpoint.samples).length;
		const exportable = checkpoint.exportable !== false;
		const row = {
			id,
			step,
			label: isMerged(checkpoint) ? MERGED : `Step ${step}`,
			merged: mergedLabel(checkpoint),
			score: scoreText(score),
			margin: marginText(score, margin),
			bar: scoreBar(score, margin),
			best: score === best,
			chosen: id === run.chosen_checkpoint_id,
			exportable,
			mergeable: !isMerged(checkpoint) && exportable,
			drawable: exportable && !images,
			refinable: exportable && images > 0,
			images,
			people: peopleText(checkpoint.person_leak),
			samples: sampleCells(checkpoint, prompts)
		};
		return { ...row, detail: detailOf(row, renderOf(run, id)) };
	});
	return { rows };
}

export function rowOf(run, checkpointId) {
	return resultGrid(run).rows.find((row) => row.id === checkpointId);
}

export function checkpointRows(run) {
	const allowed = resultActions(run).export;
	const free = allowed && !renderState(run.render).live;
	return resultGrid(run).rows.map((row) => {
		const draw = allowed && row.drawable;
		return {
			...row,
			empty: row.samples.length ? '' : draw ? DRAW_THEM : NONE_DRAWN,
			render: renderOf(run, row.id),
			draw,
			refine: allowed && row.refinable,
			ready: free && row.exportable,
			remove: allowed && row.exportable
		};
	});
}

export function pickedCheckpoint(run, checkpointId) {
	const { rows } = resultGrid(run);
	const kept = rows.filter((entry) => entry.exportable);
	const offered = kept.length ? kept : rows;
	const row =
		rows.find((entry) => entry.id === checkpointId) ??
		offered.find((entry) => entry.chosen) ??
		offered.find((entry) => entry.best) ??
		offered.find((entry) => !entry.merged) ??
		offered[0];
	return row?.id ?? null;
}

export function pickerOptions(run) {
	return resultGrid(run).rows.map((row) => ({
		id: row.id,
		text: [row.label, row.score || NO_SCORE, row.best && HIGHEST, row.chosen && EXPORTED, !row.exportable && REMOVED].filter(Boolean).join(PART)
	}));
}

function spreadOf(checkpoint) {
	return above(checkpoint.identity_margin) ? checkpoint.identity_margin : 0;
}

export function scoreBars(run, height) {
	const byId = new Map(list(run.checkpoints).map((checkpoint) => [checkpoint.id, checkpoint]));
	const rows = resultGrid(run).rows.sort((left, right) => Boolean(left.merged) - Boolean(right.merged) || left.step - right.step);
	const scored = rows.map((row) => byId.get(row.id)).filter((checkpoint) => Number.isFinite(checkpoint.identity_score));
	if (!scored.length) return [];
	const high = Math.max(...scored.map((checkpoint) => checkpoint.identity_score + spreadOf(checkpoint)));
	const low = Math.min(...scored.map((checkpoint) => checkpoint.identity_score - spreadOf(checkpoint)));
	const base = Math.max(0, low - (high - low || high) * BAR_BASE);
	const px = (value) => Math.round(((Math.min(Math.max(value, base), high) - base) / (high - base || 1)) * height);
	return rows.map((row) => {
		const checkpoint = byId.get(row.id);
		const score = checkpoint.identity_score;
		const spread = spreadOf(checkpoint);
		const shown = Number.isFinite(score);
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

function likenessProblem(run) {
	if (run.identity_available === true) return run.whole_images === true ? WHOLE_IMAGES : '';
	if (run.likeness === JUDGE) return [NO_VERDICT, run.score_problem].filter(Boolean).join(' ');
	if (run.likeness === 'cutout') return NO_CUTTER;
	return run.likeness === 'image' ? NO_IMAGE_EMBEDDER : NO_FACE_MODELS;
}

export function scoreNote(run) {
	return [likenessProblem(run), run.people_available === false && NO_PEOPLE].filter(Boolean).join(' ');
}
