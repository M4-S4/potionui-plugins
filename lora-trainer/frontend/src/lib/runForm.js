import { counted, countOf, isObject, list, positive } from './values.js';

export const QUALITY = 'sample_quality';
const EXTRA = 'extra_resolutions';
export const PROMPTS = 'sample_prompts';
export const PER_PROMPT = 'images_per_prompt';
export const PROMPTS_LIMIT = 4;
export const PER_PROMPT_LIMIT = 4;
export const OPTION_NAMES = ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'upscale', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', QUALITY, 'samples_at_start', 'sample_side', PROMPTS, PER_PROMPT, 'anchor_weight', 'rank_floor', 'face_weight', 'weight_on_face', 'preservation', 'preservation_every', 'ema_decay', EXTRA, 'caption_dropout', 'lora_kind'];
const LINE_BREAKS = /\s*[\n\r]+\s*/g;
const BOUNDED_BY_STEPS = ['warmup_steps', 'checkpoint_every', 'sample_every'];
const AT_MOST_STEPS = 'At most the number of steps.';

export function extraSides(sides, form) {
	return list(sides).filter((side) => side !== form?.resolution);
}

export function isExtra(form, side) {
	return list(form?.[EXTRA]).includes(side);
}

export function toggleExtra(form, side, on) {
	const kept = list(form[EXTRA]).filter((chosen) => chosen !== side);
	return { ...form, [EXTRA]: on ? [...kept, side].sort((a, b) => b - a) : kept };
}

export function withResolution(form) {
	return { ...form, [EXTRA]: extraSides(form[EXTRA], form) };
}

export function fitToSteps(form) {
	const steps = form.max_steps;
	if (!positive(steps)) return { form, lowered: [] };
	const lowered = BOUNDED_BY_STEPS.filter((name) => Number(form[name]) > steps);
	return { form: { ...form, ...Object.fromEntries(lowered.map((name) => [name, steps])) }, lowered };
}

export function loweredNotes(lowered, form) {
	return lowered.filter((name) => Number(form[name]) === Number(form.max_steps));
}

export function boundNote(name, lowered, form) {
	if (!BOUNDED_BY_STEPS.includes(name)) return '';
	return loweredNotes(lowered, form).includes(name) ? `Lowered to ${form.max_steps}, the number of steps.` : AT_MOST_STEPS;
}

export function formOf(options) {
	if (!isObject(options)) return null;
	const form = Object.fromEntries(OPTION_NAMES.map((name) => [name, options[name]]));
	return { ...form, [PROMPTS]: [...list(options[PROMPTS])], [PER_PROMPT]: options[PER_PROMPT] ?? 1 };
}

function written(prompts) {
	return list(prompts).map((prompt) => prompt.trim().replace(LINE_BREAKS, ' ')).filter(Boolean);
}

export function optionsOf(form) {
	if (!form) return {};
	return Object.fromEntries(OPTION_NAMES.map((name) => [name, name === PROMPTS ? written(form[name]) : form[name]]));
}

export function optionSummaries(form) {
	const { max_steps: steps, resolution, sample_every: every, rank, learning_rate: rate } = form;
	const sides = [resolution, ...list(form[EXTRA])].join(' and ');
	const drawn = written(form[PROMPTS]).length * countOf(form[PER_PROMPT]);
	return {
		steps: `${steps ?? 'no'} at ${sides} px`,
		samples: every === 0 ? 'none' : `${counted(drawn, 'image', 'images')} every ${every ?? 'no'} steps`,
		expert: `rank ${rank ?? 'not set'}, rate ${rate ?? 'not set'}`
	};
}
