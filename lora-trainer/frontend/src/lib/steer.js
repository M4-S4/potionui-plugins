import { INTERRUPTED, LIVE, RUNNING } from './runStates.js';
import { textOf } from './values.js';

const RECONFIGURABLE = [...LIVE, INTERRUPTED];
const PERIODS = ['checkpoint_every', 'sample_every'];
const LEARNING_RATE = 'learning_rate';

function given(value) {
	return value !== null && value !== undefined && value !== '';
}

export function steerActions(run) {
	const state = run?.state;
	return { now: RUNNING.includes(state) && !run.intent, periods: RECONFIGURABLE.includes(state) };
}

export function settingsForm(run) {
	const config = run?.config ?? {};
	return {
		checkpoint_every: config.checkpoints?.every_steps ?? null,
		sample_every: config.samples?.every_steps ?? null,
		[LEARNING_RATE]: config.optimizer?.lr ?? null
	};
}

export function periodsBody(form) {
	return Object.fromEntries(PERIODS.filter((name) => given(form[name])).map((name) => [name, form[name]]));
}

export function resumeBody(form) {
	return given(form?.[LEARNING_RATE]) ? { [LEARNING_RATE]: form[LEARNING_RATE] } : undefined;
}

export function sampleBody(prompt) {
	const text = textOf(prompt).trim();
	return text ? { prompt: text } : {};
}
