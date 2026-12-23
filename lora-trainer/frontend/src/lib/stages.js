import { eventTime, formatDuration, profileName } from './format.js';
import { slowdown } from './preservation.js';
import { pixelShare } from './sizes.js';

const CAPTIONS = 'caching_text';
const IMAGES = 'caching_latents';
const TRAINING = 'training';
const SAMPLING = 'sampling';
const DONE = 'done';
const ACTIVE = 'active';
const WAITING = 'waiting';
const STOPPED = 'stopped';
const TEXTS = 'texts';
const PICTURES = 'images';
const DURING = 'Samples during training';
const LABELS = {
	captions: 'Encoding the captions',
	images: 'Preparing the images',
	model: 'Loading the base model',
	baseline: 'Samples before training',
	training: 'Training',
	final: 'Last samples'
};

function seconds(ts) {
	const time = eventTime(ts);
	return time ? time.getTime() / 1000 : null;
}

function whole(value) {
	return Number.isInteger(value) && value >= 0;
}

function finite(value) {
	return typeof value === 'number' && Number.isFinite(value);
}

export function emptySession() {
	return { resumedStep: null, entries: [], step: 0, firstProgress: null, progress: null, ended: null, status: null, imageSeconds: null };
}

function counted(session, event, at) {
	const last = session.entries.at(-1);
	if (!last || last.phase !== event.phase || !whole(event.done) || !whole(event.total)) return session;
	const countStart = event.done === 0 ? at : last.countStart;
	const entry = { ...last, done: event.done, total: event.total, countStart, countAt: at };
	const paced = event.phase === SAMPLING && event.done > 0 && countStart !== null;
	const imageSeconds = paced ? (at - countStart) / event.done : session.imageSeconds;
	return { ...session, entries: [...session.entries.slice(0, -1), entry], imageSeconds };
}

const FOLDS = {
	started: (session, event) => {
		const resumedStep = whole(event.resumed_step) ? event.resumed_step : null;
		return { ...emptySession(), resumedStep, step: resumedStep ?? 0, imageSeconds: session.imageSeconds };
	},
	phase: (session, event, at) => ({
		...session,
		entries: [...session.entries, { phase: event.phase, start: at, step: session.step, done: null, total: null, countStart: null, countAt: null }]
	}),
	count: counted,
	progress: (session, event, at) => {
		if (!whole(event.step)) return session;
		const progress = { at, step: event.step, eta: finite(event.eta_s) ? event.eta_s : null };
		return { ...session, step: event.step, progress, firstProgress: session.firstProgress ?? progress };
	},
	finished: (session, event, at) => ({ ...session, ended: at, status: event.status })
};

export function foldSession(session, event) {
	const fold = FOLDS[event?.type];
	const at = fold ? seconds(event.ts) : null;
	return at === null ? session : fold(session, event, at);
}

function mean(values) {
	const usable = Array.isArray(values) ? values.filter((value) => finite(value) && value > 0) : [];
	return usable.length ? usable.reduce((sum, value) => sum + value, 0) / usable.length : null;
}

function measuredSpeed(config) {
	const measured = config.memory_preset?.measured;
	const speed = mean(measured?.steps_per_second);
	const { area, extra_areas: extra = [] } = config.buckets ?? {};
	return speed === null ? null : speed / slowdown(measured.preservation_slowdown, config.training) / pixelShare(measured.pixels, [area, ...extra]);
}

function readPlan(config) {
	const maxSteps = config?.training?.max_steps;
	if (!whole(maxSteps) || maxSteps === 0) return null;
	const every = whole(config.samples?.every_steps) ? config.samples.every_steps : 0;
	const prompts = Array.isArray(config.samples?.prompts) ? config.samples.prompts.length : 0;
	return {
		maxSteps,
		every,
		prompts,
		sampling: every > 0 && prompts > 0,
		atStart: config.samples?.at_start !== false,
		profile: profileName(config.samples?.profile),
		speed: measuredSpeed(config)
	};
}

function rendersBetween(after, plan) {
	if (!plan.sampling) return 0;
	return Math.max(0, Math.ceil(plan.maxSteps / plan.every) - 1 - Math.floor(after / plan.every));
}

function pace(entry) {
	return entry.done > 0 && entry.countStart !== null ? (entry.countAt - entry.countStart) / entry.done : null;
}

function context(session, config, now, live) {
	const plan = readPlan(config);
	if (!plan) return null;
	const entries = session.entries;
	const sampled = entries.filter((entry) => entry.phase === SAMPLING);
	const baselineWanted = plan.sampling && plan.atStart && session.resumedStep === null;
	const baseline = baselineWanted ? sampled[0] : undefined;
	const final = sampled.find((entry) => entry.step >= plan.maxSteps);
	const running = live && session.ended === null;
	return { session, plan, now, running, entries, last: entries.at(-1), baseline, final, baselineWanted };
}

function after(view, entry) {
	const index = view.entries.indexOf(entry);
	return index >= 0 ? view.entries[index + 1] : undefined;
}

function state(view, entry, complete) {
	if (!entry) return WAITING;
	if (complete) return DONE;
	if (view.running) return ACTIVE;
	return view.session.status === DONE ? DONE : STOPPED;
}

function countStage(view, key, entry, unit, sampling) {
	const next = entry ? after(view, entry) : undefined;
	const stageState = state(view, entry, next !== undefined);
	const end = next?.start ?? view.session.ended;
	const imageSeconds = sampling ? view.session.imageSeconds : null;
	const perItem = entry ? pace(entry) ?? imageSeconds : null;
	const named = sampling && view.plan.profile ? `${LABELS[key]} (${view.plan.profile})` : LABELS[key];
	const stage = { key, label: named, state: stageState, detail: '', fraction: 0, left: null };
	if (stageState === DONE) {
		const took = end !== null && end !== undefined ? formatDuration(end - entry.start) : '';
		const detail = entry.total === 0 ? 'Already prepared' : entry.total === null ? `Took ${took}` : `${entry.total} ${unit} in ${took}`;
		return { ...stage, detail, fraction: 1, left: 0 };
	}
	if (stageState === WAITING) {
		return { ...stage, left: imageSeconds !== null ? view.plan.prompts * imageSeconds : null };
	}
	if (entry.total === null) return { ...stage, detail: 'Starting' };
	if (entry.total === 0) return { ...stage, detail: 'Already prepared', fraction: 1, left: 0 };
	const fraction = entry.done / entry.total;
	const left = perItem !== null ? perItem * (entry.total - entry.done) : null;
	return { ...stage, detail: `${entry.done} of ${entry.total} ${unit}`, fraction, left };
}

function modelStage(view) {
	const entry = view.entries.find((found) => found.phase === TRAINING);
	const next = entry ? after(view, entry) : undefined;
	const firstProgress = view.session.firstProgress;
	const ends = [next?.start, firstProgress?.at].filter((value) => value !== undefined && value >= (entry?.start ?? 0));
	const end = ends.length ? Math.min(...ends) : null;
	const stageState = state(view, entry, end !== null);
	const stage = { key: 'model', label: LABELS.model, state: stageState, detail: '', fraction: null, left: null };
	if (stageState === DONE) return { ...stage, detail: end !== null ? `Took ${formatDuration(end - entry.start)}` : '', fraction: 1, left: 0 };
	if (stageState === ACTIVE) return { ...stage, detail: `Running for ${formatDuration(view.now - entry.start)}` };
	return { ...stage, fraction: stageState === WAITING ? 0 : null };
}

function trainingStage(view) {
	const { session, plan, last } = view;
	const complete = session.step >= plan.maxSteps || view.final !== undefined;
	const entered = session.firstProgress !== null;
	const stageState = entered || complete ? state(view, true, complete) : WAITING;
	const steps = `Step ${session.step} of ${plan.maxSteps}`;
	const stage = { key: 'training', label: LABELS.training, state: stageState, detail: '', fraction: session.step / plan.maxSteps, left: null, unknown: false };
	if (stageState === DONE) return { ...stage, detail: steps, fraction: 1, left: 0 };
	if (stageState === STOPPED) return { ...stage, detail: steps };
	const drawing = stageState === ACTIVE && last?.phase === SAMPLING ? last : null;
	const imageSeconds = session.imageSeconds;
	let left;
	if (session.progress) {
		const until = drawing ? drawing.start : view.now;
		left = session.progress.eta !== null ? Math.max(0, session.progress.eta - Math.max(0, until - session.progress.at)) : null;
	} else {
		left = plan.speed !== null ? (plan.maxSteps - (session.resumedStep ?? 0)) / plan.speed : null;
	}
	let drawingLeft = 0;
	if (drawing) {
		drawingLeft = drawing.total !== null && imageSeconds !== null ? imageSeconds * (drawing.total - drawing.done) : null;
	}
	const renders = rendersBetween(drawing ? drawing.step : session.step, plan);
	const rendersLeft = renders === 0 ? 0 : imageSeconds !== null ? renders * plan.prompts * imageSeconds : null;
	const unknown = drawingLeft === null || rendersLeft === null;
	const total = left === null ? null : left + (drawingLeft ?? 0) + (rendersLeft ?? 0);
	const detail = drawing && drawing.total !== null ? `${steps}, drawing samples ${drawing.done} of ${drawing.total}` : stageState === ACTIVE ? steps : '';
	return { ...stage, state: stageState, detail, fraction: stageState === WAITING ? 0 : stage.fraction, left: total, unknown };
}

export function runStages(session, config, now, live) {
	const view = context(session, config, now, live);
	if (!view) return { stages: [], left: null, unknown: [] };
	const find = (phase) => view.entries.find((entry) => entry.phase === phase);
	const stages = [
		countStage(view, 'captions', find(CAPTIONS), TEXTS, false),
		countStage(view, 'images', find(IMAGES), PICTURES, false),
		modelStage(view)
	];
	if (view.baselineWanted) stages.push(countStage(view, 'baseline', view.baseline, PICTURES, true));
	stages.push(trainingStage(view));
	if (view.plan.sampling) stages.push(countStage(view, 'final', view.final, PICTURES, true));
	const shown = stages.map(({ unknown, ...stage }) => (view.running ? stage : { ...stage, left: null }));
	if (!view.running) return { stages: shown, left: null, unknown: [] };
	const unknown = stages.flatMap((stage) => [
		...(stage.left === null ? [stage.label] : []),
		...(stage.unknown ? [DURING] : [])
	]);
	const left = stages.reduce((sum, stage) => sum + (stage.left ?? 0), 0);
	return { stages: shown, left, unknown };
}

export function timeLeftText(plan) {
	if (plan.left === null) return '';
	const missing = plan.unknown.length ? `Not counted yet: ${plan.unknown.map((label) => label.toLowerCase()).join(', ')}` : '';
	if (plan.left < 1) return missing ? `Time left not known yet. ${missing}` : 'Almost done';
	const left = formatDuration(plan.left);
	return missing ? `At least ${left} left. ${missing}` : `About ${left} left`;
}
