import { PROSE } from './items.js';
import { recipeLabel } from './datasetForm.js';
import { countOf, counted, list, textOf } from './values.js';

export const POLL_MS = 1500;
const IDLE = 'idle';
const RUNNING = 'running';
const DONE = 'done';
const FAILED = 'failed';
const CANCELLED = 'cancelled';
const RESUMABLE = [CANCELLED, FAILED];
const NO_WRITER = 'Captions cannot be written automatically on this server';
const NOTHING_TO_CAPTION = 'Every active image already has a caption';
const STOPPED = 'Captioning stopped on an error';
const STYLES = {
	[PROSE]: { label: 'Prose', placeholder: 'Describe what changes from one image to the next' },
	tags: { label: 'Tags', placeholder: '1girl, smile, upper body, park, daylight' },
	json: { label: 'JSON', placeholder: '{"high_level_description": "…", "compositional_deconstruction": {…}}' }
};
const HELP = {
	[PROSE]: 'An image may have up to three caption variants; training picks one of its captions at random at each step.',
	tags: 'Write them as tags separated by commas. A model that reads tags trains on these captions, the others on the prose ones.',
	json: 'Write each one as a JSON object; the words go at the start of its high_level_description. A model that reads JSON trains on these captions, the others on the prose ones.'
};

export function styleHelp(style) {
	return HELP[style] ?? '';
}

export function styleLabel(style) {
	return STYLES[style]?.label ?? style;
}

export function stylePlaceholder(style) {
	return STYLES[style]?.placeholder ?? '';
}

function readStyles(value) {
	const styles = list(value).filter((style) => typeof style === 'string');
	return styles.length ? styles : [PROSE];
}

export function readJob(data) {
	return {
		state: textOf(data?.state) || IDLE,
		total: countOf(data?.total),
		done: countOf(data?.done),
		failed: countOf(data?.failed),
		error: textOf(data?.error?.message),
		template: textOf(data?.template),
		style: textOf(data?.style) || PROSE,
		styles: readStyles(data?.styles)
	};
}

export function nextJob(previous, data) {
	const next = readJob(data);
	return { ...next, template: next.template || previous.template, styles: data?.styles ? next.styles : previous.styles };
}

export function readWriter(data) {
	if (data?.available === true) return { available: true, message: textOf(data.message) };
	return { available: false, message: textOf(data?.message) || NO_WRITER };
}

const processed = (job) => job.done + job.failed;

export function jobPercent(job) {
	return job.total ? Math.round((processed(job) * 100) / job.total) : 0;
}

export function isRunning(job) {
	return job.state === RUNNING;
}

export function isFailed(job) {
	return job.state === FAILED;
}

export function canResume(job, uncaptioned, style = PROSE) {
	return job.style === style && RESUMABLE.includes(job.state) && uncaptioned > 0;
}

export function startBlocker(writer, uncaptioned) {
	if (!writer.available) return writer.message;
	return uncaptioned > 0 ? '' : NOTHING_TO_CAPTION;
}

export function otherTypeNote(types, recipes, recipe) {
	if (!types.length) return '';
	const written = [...new Set(types)].map((id) => recipeLabel(recipes, id)).join(' and ');
	return `${counted(types.length, 'caption was', 'captions were')} written for the type ${written}, and may describe what ${recipeLabel(recipes, recipe)} should leave out.`;
}

function failedNote(job) {
	return job.failed ? `, ${job.failed} could not be captioned` : '';
}

const LINES = {
	[RUNNING]: (job) => `Writing captions: ${processed(job)} of ${job.total} images${failedNote(job)}`,
	[DONE]: (job) => `Captions written: ${job.done} of ${job.total} images${failedNote(job)}`,
	[CANCELLED]: (job) => `Captioning cancelled after ${processed(job)} of ${job.total} images`,
	[FAILED]: (job) => job.error || STOPPED
};

export function jobLine(job) {
	const line = LINES[job.state]?.(job) ?? '';
	return line && job.styles.length > 1 ? `${styleLabel(job.style)}. ${line}` : line;
}

export function modelStyleNote(style, modelStyle, family) {
	if (!family) return '';
	return style === modelStyle ? `${family}, the chosen model, trains on these.` : `${family}, the chosen model, trains on the ${styleLabel(modelStyle)} captions instead.`;
}
