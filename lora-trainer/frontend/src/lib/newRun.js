import { formatBytes } from './format.js';
import { groupFindings } from './preflight.js';

export const OPTION_NAMES = ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', 'sample_prompts'];
const PROMPTS = 'sample_prompts';
const LINE = '\n';
const CHOICES = ['resolution', 'scheduler'];
const PREFLIGHT_FAILED = 'preflight_failed';
const NO_PRESET = 'No memory profile was measured for this file format yet';

function isObject(value) {
	return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

function list(value) {
	return Array.isArray(value) ? value : [];
}

export function readBaseModels(choices, data) {
	const offered = new Map(list(data?.models).filter(isObject).map((model) => [model.model_id, model]));
	const models = choices
		.filter((choice) => offered.has(choice.id))
		.map((choice) => {
			const preset = offered.get(choice.id).memory_preset;
			return filled(preset) ? { ...choice, preset, reason: '' } : { ...choice, preset: null, reason: NO_PRESET };
		});
	return { models, choices: Object.fromEntries(CHOICES.map((name) => [name, list(data?.choices?.[name])])) };
}

function formOf(options) {
	if (!isObject(options)) return null;
	return Object.fromEntries(OPTION_NAMES.map((name) => [name, name === PROMPTS ? list(options[name]).join(LINE) : options[name]]));
}

function prompts(text) {
	return text.split(LINE).map((prompt) => prompt.trim()).filter(Boolean);
}

export function optionsOf(form) {
	if (!form) return {};
	return Object.fromEntries(OPTION_NAMES.map((name) => [name, name === PROMPTS ? prompts(form[name]) : form[name]]));
}

function keyOf(plan, form) {
	return JSON.stringify([plan?.models, optionsOf(form)]);
}

function diskOf(data) {
	const needed = formatBytes(data?.estimate?.total);
	const free = formatBytes(data?.free_bytes);
	return needed && free ? { needed, free } : null;
}

export function checked(plan, data) {
	const form = formOf(data?.options);
	return {
		form,
		key: keyOf(plan, form),
		canLaunch: data?.can_launch === true && form !== null,
		request: { models: plan.models, options: data?.options },
		disk: diskOf(data)
	};
}

export function isStale(check, plan, form) {
	return check !== null && check.key !== keyOf(plan, form);
}

export function launchReady(check, plan, form) {
	return check !== null && check.canLaunch && !isStale(check, plan, form);
}

export function launchBody(datasetId, check) {
	return { dataset_id: datasetId, ...check.request };
}

export function refusedFindings(error, items) {
	return error.code === PREFLIGHT_FAILED ? groupFindings({ findings: error.items }, items) : null;
}
