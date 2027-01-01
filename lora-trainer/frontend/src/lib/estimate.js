import { formatBytes } from './format.js';
import { isPreserving, slowdown } from './preservation.js';
import { pixelShare } from './sizes.js';
import { above, countOf, counted, isObject, textOf, whole } from './values.js';

const MINUTE = 60;
const HOUR = 60;
const MIB = 1024 * 1024;
const NOTHING = [0, 0];
const SERVER = 'server';
const REFERENCE = 'reference';
const SCALED = 'scaled';
const OTHER = 'other';
export const UNTIMED = 'No training was timed with this model yet. The first run on this server will give the time.';
export const UNTIMED_PRESERVATION = 'Trigger word only takes longer, by how much was not timed with this model yet.';

function spanOf(entry) {
	return Array.isArray(entry?.seconds) && entry.seconds.length === 2 && entry.seconds.every(above) ? entry.seconds : null;
}

function times(span, factor) {
	return span.map((seconds) => seconds * factor);
}

function sum(spans) {
	return spans.reduce((total, span) => total.map((seconds, index) => seconds + span[index]), NOTHING);
}

function timed(entry) {
	const seconds = spanOf(entry);
	return seconds && { seconds, source: entry.source };
}

export function readTiming(data) {
	const images = isObject(data?.images) ? data.images : {};
	const read = Object.entries(images).map(([name, entry]) => [name, timed(entry) && above(entry.side) ? { ...timed(entry), side: entry.side } : null]);
	return {
		step: timed(data?.step),
		pixels: above(data?.pixels) ? data.pixels : null,
		slowdown: above(data?.preservation_slowdown) ? data.preservation_slowdown : null,
		images: Object.fromEntries(read.filter(([, entry]) => entry)),
		preparing: above(data?.preparing_seconds) ? data.preparing_seconds : null,
		referenceCard: textOf(data?.reference_card)
	};
}

function trainedSides(options) {
	return [options?.resolution, ...(options?.extra_resolutions ?? [])].filter(above);
}

export function needsAt(needs, options) {
	const side = Math.max(0, ...trainedSides(options));
	const found = needs?.larger?.[side];
	return found === undefined ? needs : found;
}

function trainingSpan(options, timing) {
	const steps = options.max_steps;
	if (!timing.step || !above(steps) || (isPreserving(options) && timing.slowdown === null)) return null;
	return times(timing.step.seconds, steps * slowdown(timing.slowdown, options) * pixelShare(timing.pixels, trainedSides(options).map((side) => side ** 2)));
}

function sampleRounds({ max_steps: steps, sample_every: every, samples_at_start: atStart }) {
	return Math.ceil(steps / every) + (atStart ? 1 : 0);
}

function imagesPerRound(options) {
	return options.sample_prompts.length * countOf(options.images_per_prompt);
}

function samplesSpan(options, timing) {
	const { sample_every: every, max_steps: steps } = options;
	if (every === 0) return NOTHING;
	const image = timing.images[options.sample_quality];
	if (!image || !whole(every) || !above(steps)) return null;
	return times(image.seconds, sampleRounds(options) * imagesPerRound(options) * pixelShare(image.side ** 2, [options.sample_side ** 2]));
}

export function estimateRun(options, timing) {
	if (!isObject(options) || !timing) return null;
	const training = trainingSpan(options, timing);
	const samples = samplesSpan(options, timing);
	const preparing = timing.preparing === null ? null : [timing.preparing, timing.preparing];
	const missing = [preparing ? '' : 'preparing the images', samples ? '' : 'the sample images'].filter(Boolean);
	return {
		preparing,
		training,
		samples,
		total: training && sum([preparing, training, samples].filter(Boolean)),
		missing
	};
}

function minutes(seconds) {
	return Math.max(1, Math.round(seconds / MINUTE));
}

function minutesText(count) {
	if (count < HOUR) return `${count} min`;
	const rest = count % HOUR;
	return rest ? `${Math.floor(count / HOUR)} h ${rest} min` : `${count / HOUR} h`;
}

export function spanText(span) {
	if (!span) return '';
	if (span[1] <= 0) return 'none';
	const [least, most] = span.map(minutes);
	return least === most ? minutesText(least) : `${minutesText(least)} to ${minutesText(most)}`;
}

export function totalText(estimate) {
	if (!estimate?.total) return '';
	const [least, most] = estimate.total.map(minutes);
	if (least !== most) return spanText(estimate.total);
	return `${estimate.missing?.length ? 'at least' : 'about'} ${minutesText(least)}`;
}

export function samplesNote(options, timing) {
	const { sample_every: every, max_steps: steps } = options;
	if (every === 0) return 'No sample image is drawn during the run.';
	const images = imagesPerRound(options);
	if (!above(every) || !above(steps) || !images) return '';
	const span = timing ? samplesSpan(options, timing) : null;
	const added = span ? ` Adds ${span[0] === span[1] ? 'about ' : ''}${spanText(span)}.` : '';
	return `${counted(options.sample_prompts.length, 'prompt', 'prompts')} x ${options.images_per_prompt} = ${counted(images, 'image', 'images')} each time, ${counted(sampleRounds(options), 'time', 'times')}.${added}`;
}

export function readyAt(estimate, now) {
	return estimate?.total ? estimate.total.map((seconds) => new Date(now.getTime() + seconds * 1000)) : null;
}

const SOURCES = {
	[SERVER]: () => 'From the last runs on this server.',
	[REFERENCE]: (card, reference) => `Measured on a ${reference}, the same card as this server.`,
	[SCALED]: (card, reference) => `Estimated for the ${card} of this server, from runs timed on a ${reference}. The first run here will replace it.`,
	[OTHER]: (card, reference) => `Timed on a ${reference}. ${card ? `The ${card} of this server` : 'The card of this server'} will take another time, which the first run here will give.`
};

export function sourceNote(estimate, options, timing, card) {
	if (!timing || !estimate) return '';
	if (!estimate.training) return timing.step ? UNTIMED_PRESERVATION : UNTIMED;
	const note = SOURCES[timing.step.source]?.(card, timing.referenceCard) ?? '';
	const guessed = timing.step.source !== SCALED && above(estimate.samples?.[1]) && timing.images[options.sample_quality]?.source === SCALED;
	const largest = Math.max(...trainedSides(options));
	return [
		note,
		guessed && 'The time of the sample images is estimated from their step count.',
		largest ** 2 > timing.pixels && `The time at ${largest} pixels is estimated from the number of pixels.`
	].filter(Boolean).join(' ');
}

function gigabytes(mib) {
	return formatBytes(mib * MIB);
}

export function memoryOf(needs, freeMib, totalMib) {
	if (!above(needs?.vram_mib)) return null;
	const needed = needs.vram_mib;
	const scale = above(totalMib) ? totalMib : above(freeMib) ? Math.max(needed, freeMib) : null;
	const base = {
		needed: gigabytes(needed),
		free: above(freeMib) ? gigabytes(freeMib) : '',
		total: above(totalMib) ? gigabytes(totalMib) : '',
		estimated: needs.estimated === true,
		percent: scale ? Math.min(100, (needed / scale) * 100) : null
	};
	if (above(totalMib) && totalMib < needed) return { ...base, tone: 'danger', note: 'The card of this server is too small for this model: the run will not start.' };
	if (!above(freeMib)) return { ...base, tone: 'muted', note: 'The free memory of the card could not be read.' };
	if (freeMib < needed) return { ...base, tone: 'warning', note: 'The run first releases the models this server keeps loaded. If that is not enough, close the other programs that use the card.' };
	return { ...base, tone: 'success', note: '' };
}
