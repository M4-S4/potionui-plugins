import { above, list, rounded, textOf } from './values.js';

const PLACES = 8;
const PAD = 0.15;
const FLAT = 0.05;

function drawnOf(samples, index) {
	return new Map(samples.filter((sample) => !sample.prompt && sample.index === index).map((sample) => [sample.step, sample.name]));
}

function plannedSteps(config, reached) {
	const total = config?.training?.max_steps;
	const { every_steps: every, at_start: atStart } = config?.samples ?? {};
	if (!above(total) || !above(every)) return [];
	const steps = [];
	for (let step = atStart ? 0 : every; step < total; step += every) steps.push(step);
	return [...steps, total].filter((step) => step > reached);
}

export function portraitSteps(samples, config, index, live) {
	const drawn = drawnOf(samples, index);
	const reached = Math.max(-1, ...drawn.keys());
	const done = [...drawn].map(([step, name]) => ({ step, name })).sort((left, right) => left.step - right.step);
	const next = live ? plannedSteps(config, reached).map((step) => ({ step, name: null })) : [];
	const room = Math.max(1, PLACES - done.length);
	return next.length > room ? [...done, ...next.slice(0, room - 1), next.at(-1)] : [...done, ...next];
}

export function shownStep(steps, picked) {
	const drawn = steps.filter(({ name }) => name);
	return drawn.find(({ step }) => step === picked) ?? drawn.at(-1) ?? null;
}

export function nextShown(steps, current) {
	return steps.find(({ step, name }) => name && step > current) ?? null;
}

export function promptChoices(config) {
	return list(config?.samples?.prompts).map((prompt, index) => ({ id: index, label: `Sample ${index + 1}`, prompt: textOf(prompt) }));
}

export function readLive(data) {
	return {
		step: Number.isInteger(data?.step) ? data.step : null,
		images: list(data?.images).map((image) => ({ file: image.file, itemId: image.item_id, mediaRef: image.media_ref ?? null, times: image.times, learning: image.learning === true })),
		scores: list(data?.scores).filter((point) => Number.isFinite(point?.score)),
		scored: data?.scored === true,
		likeness: textOf(data?.likeness)
	};
}

export function likenessCurve(scores, total, width, height) {
	if (!scores.length) return { path: '', points: [] };
	const values = scores.map(({ score }) => score);
	const pad = Math.max(FLAT, (Math.max(...values) - Math.min(...values)) * PAD);
	const [low, high] = [Math.min(...values) - pad, Math.max(...values) + pad];
	const last = Math.max(above(total) ? total : 0, scores.at(-1).step, 1);
	const points = scores.map(({ step, score }) => ({
		step,
		x: rounded((step / last) * width),
		y: rounded(((high - score) / (high - low)) * height),
		text: score.toFixed(2)
	}));
	return { path: points.map(({ x, y }, index) => `${index ? 'L' : 'M'}${x},${y}`).join(''), points };
}

const JUDGE = 'judge';
const COMPARED = {
	image: 'How close the samples are to the images of the dataset.',
	cutout: 'How close the subject of the samples is to the one of the dataset, both cut out of their background.'
};

export function likenessNote({ scored, scores, likeness }, live) {
	if (scores.length) return COMPARED[likeness] ?? 'How close the faces of the samples are to the ones of the dataset.';
	if (likeness === JUDGE) return 'A pose is not compared during the training: a language model that sees images looks at the samples on the Results page.';
	if (!live) return 'The likeness was not followed during this training.';
	return scored ? 'The first point comes after the first samples.' : 'The likeness is computed at the end: this server cannot do it on the processor during a training.';
}
