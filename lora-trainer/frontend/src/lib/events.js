import { EVENT_PAGE } from './client.js';
import { formatBytes, formatDuration } from './format.js';
import { emptySession, foldSession } from './stages.js';

const CURVE_POINTS = 500;
const MEGABYTE = 1024 * 1024;
const WARNING = 'warning';
const DANGER = 'danger';
const PHASES = {
	caching_text: 'Caching the captions',
	caching_latents: 'Caching the images',
	training: 'Training',
	sampling: 'Drawing samples',
	exporting: 'Exporting'
};
const ENDINGS = {
	done: (step) => `Training finished at step ${step}`,
	stopped: (step) => `Stopped at step ${step}`,
	yielded: (step) => `Paused at step ${step} to give the graphics card to a generation`,
	failed: (step) => `Failed at step ${step}`
};
const ENDED = (step) => `Ended at step ${step}`;
const NO_WARNING_TEXT = 'The engine sent a warning';
const NO_ERROR_CLASS = 'unknown';

function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

function finite(value) {
	return typeof value === 'number' && Number.isFinite(value);
}

function line(event, text, tone = '') {
	return { ts: event.ts, text, tone };
}

const JOURNAL = {
	phase: (event) => line(event, PHASES[event.phase] ?? event.phase),
	warning: (event) => line(event, filled(event.message) ? event.message : NO_WARNING_TEXT, WARNING),
	checkpoint: (event) => line(event, `Checkpoint saved at step ${event.step}`),
	error: (event) => line(event, `Error: ${filled(event.class) ? event.class.replaceAll('_', ' ') : NO_ERROR_CLASS}`, DANGER),
	finished: (event) => line(event, (ENDINGS[event.status] ?? ENDED)(event.step), event.status === 'failed' ? DANGER : '')
};

export function emptyFeed() {
	return { offset: 0, progress: null, points: [], samples: [], journal: [], session: emptySession() };
}

function withProgress(feed, event) {
	const drawn = Number.isInteger(event.step) && finite(event.loss);
	const points = drawn ? [...feed.points.filter((point) => point.step < event.step), { step: event.step, loss: event.loss }] : feed.points;
	return { ...feed, progress: event, points };
}

export function sampleName(path) {
	return filled(path) ? path.split('/').at(-1) : '';
}

function withSample(feed, event) {
	const name = sampleName(event.path);
	if (!name || feed.samples.some((known) => known.name === name)) return feed;
	return { ...feed, samples: [...feed.samples, { step: event.step, name, index: event.prompt_index, prompt: filled(event.prompt) ? event.prompt : '' }] };
}

function logged(feed, event) {
	if (event?.type === 'progress') return withProgress(feed, event);
	if (event?.type === 'sample') return withSample(feed, event);
	const journal = JOURNAL[event?.type];
	return journal ? { ...feed, journal: [...feed.journal, journal(event)] } : feed;
}

function folded(feed, event) {
	const next = logged(feed, event);
	const session = foldSession(feed.session, event);
	return session === feed.session ? next : { ...next, session };
}

export function foldPage(feed, requested, page) {
	if (requested !== feed.offset || !Array.isArray(page?.events)) return feed;
	if (!Number.isInteger(page.offset) || page.offset < requested) return feed;
	return { ...page.events.reduce(folded, feed), offset: page.offset };
}

export async function readEvents(fetchPage, feed) {
	let current = feed;
	for (;;) {
		const result = await fetchPage(current.offset);
		if (!result.ok) return { feed: current, error: result.error };
		const next = foldPage(current, current.offset, result.data);
		if (next === current || result.data.events.length < EVENT_PAGE) return { feed: next, error: null };
		current = next;
	}
}

export function sampleGroups(samples) {
	const steps = [...new Set(samples.map((entry) => entry.step))].sort((left, right) => right - left);
	return steps.map((step) => ({
		step,
		names: samples
			.filter((entry) => entry.step === step && !entry.prompt)
			.sort((left, right) => left.index - right.index)
			.map((entry) => entry.name),
		free: samples.filter((entry) => entry.step === step && entry.prompt).map(({ name, prompt }) => ({ name, prompt }))
	}));
}

const FIGURES = [
	['Loss', 'loss', (value) => (finite(value) ? value.toFixed(4) : '')],
	['Smoothed loss', 'loss_ema', (value) => (finite(value) ? value.toFixed(4) : '')],
	['Speed', 'it_s', (value) => (finite(value) ? `${value.toFixed(2)} steps/s` : ''), true],
	['Peak memory', 'vram_peak_mb', (value) => (finite(value) ? formatBytes(value * MEGABYTE) : '')],
	['Time left', 'eta_s', formatDuration, true]
];

export function progressFigures(progress, live) {
	if (!progress) return [];
	return FIGURES.filter(([, , , whileLive]) => live || !whileLive)
		.map(([label, field, format]) => ({ label, value: format(progress[field]) }))
		.filter((figure) => figure.value);
}

function spread(points) {
	if (points.length <= CURVE_POINTS) return points;
	const last = points.length - 1;
	return Array.from({ length: CURVE_POINTS }, (_, index) => points[Math.round((index * last) / (CURVE_POINTS - 1))]);
}

export const rounded = (value) => Math.round(value * 100) / 100;

export function lossPath(points, width, height) {
	if (!points.length) return '';
	const middle = height / 2;
	if (points.length === 1) return `M0,${middle}L${width},${middle}`;
	const shown = spread(points);
	const losses = shown.map((point) => point.loss);
	const [low, high] = [Math.min(...losses), Math.max(...losses)];
	const [first, last] = [shown[0].step, shown.at(-1).step];
	const x = (step) => rounded(((step - first) / (last - first)) * width);
	const y = (loss) => (high === low ? middle : rounded(((high - loss) / (high - low)) * height));
	return shown.map((point, index) => `${index ? 'L' : 'M'}${x(point.step)},${y(point.loss)}`).join('');
}
