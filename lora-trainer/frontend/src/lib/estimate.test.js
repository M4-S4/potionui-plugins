import { test } from 'node:test';
import assert from 'node:assert/strict';
import { UNTIMED, UNTIMED_PRESERVATION, estimateRun, memoryOf, needsAt, readTiming, readyAt, samplesNote, sourceNote, spanText, totalText } from './estimate.js';

const DATA = {
	step: { seconds: [2, 2], source: 'reference' },
	pixels: 1048576,
	preservation_slowdown: 2.5,
	images: { faithful: { seconds: [150, 150], side: 1024, source: 'reference' }, fast: { seconds: [75, 75], side: 1024, source: 'scaled' } },
	preparing_seconds: 300,
	reference_card: 'GeForce RTX 4070 Ti'
};
const TIMING = readTiming(DATA);
const OPTIONS = {
	max_steps: 900, resolution: 1024, extra_resolutions: [], preservation: 0, preservation_every: 1,
	sample_every: 300, samples_at_start: true, sample_quality: 'faithful', sample_side: 1024, sample_prompts: ['a', 'b'], images_per_prompt: 1
};
const training = (options) => estimateRun({ ...OPTIONS, ...options }, TIMING).training[0];
const samples = (options) => estimateRun({ ...OPTIONS, ...options }, TIMING).samples[0];

test('the total adds the preparation, the training and the samples', () => {
	const estimate = estimateRun(OPTIONS, TIMING);

	assert.deepEqual(estimate, { preparing: [300, 300], training: [1800, 1800], samples: [1200, 1200], total: [3300, 3300], missing: [] });
	assert.equal(totalText(estimate), 'about 55 min');
	assert.deepEqual(readyAt(estimate, new Date('2026-12-23T10:00:00Z')).map((date) => date.toISOString()), ['2026-12-23T10:55:00.000Z', '2026-12-23T10:55:00.000Z']);
});

test('the training follows the steps, the sizes and the share of the steps that preserve', () => {
	assert.equal(training({ max_steps: 450 }), 900);
	assert.equal(training({ extra_resolutions: [768] }), 1800 * (1 + 0.5625) / 2);
	assert.equal(training({ preservation: 1 }), 4500);
	assert.equal(training({ preservation: 1, preservation_every: 3 }), 2700);
});

test('the samples follow the rounds, the prompts, the quality and the size', () => {
	assert.equal(samples({ samples_at_start: false }), 900);
	assert.equal(samples({ max_steps: 901 }), 1500);
	assert.equal(samples({ sample_quality: 'fast' }), 600);
	assert.equal(samples({ sample_side: 512 }), 300);
	assert.equal(samples({ images_per_prompt: 3 }), 3600);
	assert.equal(samples({ sample_every: 0 }), 0);
});

test('what was never timed is left out of the total and named', () => {
	const estimate = estimateRun({ ...OPTIONS, sample_quality: 'lost' }, readTiming({ ...DATA, preparing_seconds: null }));

	assert.deepEqual(estimate.total, [1800, 1800]);
	assert.equal(totalText(estimate), 'at least 30 min');
	assert.deepEqual(estimate.missing, ['preparing the images', 'the sample images']);
});

test('without a training time there is no total, and the note says why', () => {
	const untimed = readTiming({ ...DATA, step: null });
	const blind = readTiming({ ...DATA, preservation_slowdown: null });
	const strict = { ...OPTIONS, preservation: 1 };

	assert.equal(estimateRun(OPTIONS, untimed).total, null);
	assert.equal(totalText(estimateRun(OPTIONS, untimed)), '');
	assert.equal(readyAt(estimateRun(OPTIONS, untimed), new Date()), null);
	assert.equal(sourceNote(estimateRun(OPTIONS, untimed), OPTIONS, untimed, null), UNTIMED);
	assert.equal(sourceNote(estimateRun(strict, blind), strict, blind, null), UNTIMED_PRESERVATION);
	assert.deepEqual(estimateRun(OPTIONS, blind).training, [1800, 1800]);
});

test('a half-typed option gives no estimate for what it sets', () => {
	assert.equal(estimateRun({ ...OPTIONS, max_steps: null }, TIMING).total, null);
	assert.equal(estimateRun({ ...OPTIONS, sample_every: null }, TIMING).samples, null);
	assert.equal(estimateRun(null, TIMING), null);
	assert.equal(estimateRun(OPTIONS, null), null);
});

test('an answer that cannot be read gives no time', () => {
	assert.deepEqual(readTiming(null), { step: null, pixels: null, slowdown: null, images: {}, preparing: null, referenceCard: '' });
	assert.equal(readTiming({ step: { seconds: [1] } }).step, null);
});

test('the note tells a measure from an estimate and names the cards', () => {
	const note = (source, card, options = OPTIONS) => {
		const timing = readTiming({ ...DATA, step: { seconds: [2, 3], source } });
		return sourceNote(estimateRun(options, timing), options, timing, card);
	};

	assert.match(note('server', 'GeForce RTX 3060'), /^From the last runs on this server\.$/);
	assert.match(note('reference', 'GeForce RTX 4070 Ti'), /^Measured on a GeForce RTX 4070 Ti/);
	assert.match(note('scaled', 'GeForce RTX 3060'), /^Estimated for the GeForce RTX 3060 of this server, from runs timed on a GeForce RTX 4070 Ti/);
	assert.match(note('other', null), /The card of this server will take another time/);
	assert.match(note('reference', 'GeForce RTX 4070 Ti', { ...OPTIONS, sample_quality: 'fast' }), /estimated from their step count/);
});

test('a range is shown as such, in minutes and hours', () => {
	assert.equal(spanText([3000, 4500]), '50 min to 1 h 15 min');
	assert.equal(spanText([3600, 3610]), '1 h');
	assert.equal(spanText([10, 10]), '1 min');
	assert.equal(spanText([0, 0]), 'none');
	assert.equal(spanText(null), '');
	assert.equal(totalText({ total: [3000, 4500] }), '50 min to 1 h 15 min');
});

test('the memory compares the need with the free and the whole memory of the card', () => {
	const needs = { vram_mib: 10240 };

	assert.deepEqual(memoryOf(needs, 11264, 12288), { needed: '10.0 GB', free: '11.0 GB', total: '12.0 GB', estimated: false, percent: (10240 / 12288) * 100, tone: 'success', note: '' });
	assert.equal(memoryOf(needs, 9000, 12288).tone, 'warning');
	assert.equal(memoryOf(needs, 7000, 8192).tone, 'danger');
	assert.equal(memoryOf(needs, 7000, 8192).percent, 100);
	assert.equal(memoryOf(needs, null, null).percent, null);
	assert.equal(memoryOf({ ...needs, estimated: true }, 11264, 12288).estimated, true);
	assert.equal(memoryOf(null, 1, 1), null);
});

test('the samples note counts the images of a round, the rounds and the time they add', () => {
	assert.equal(samplesNote({ ...OPTIONS, images_per_prompt: 2 }, TIMING), '2 prompts x 2 = 4 images each time, 4 times. Adds about 40 min.');
	assert.equal(samplesNote(OPTIONS, null), '2 prompts x 1 = 2 images each time, 4 times.');
	assert.match(samplesNote({ ...OPTIONS, sample_every: 0 }, TIMING), /^No sample image/);
	assert.equal(samplesNote({ ...OPTIONS, sample_prompts: [] }, TIMING), '');
	assert.equal(samplesNote({ ...OPTIONS, max_steps: null }, TIMING), '');
});

test('the memory needed is that of the largest size trained', () => {
	const needs = { vram_mib: 9000, larger: { 2048: { vram_mib: 9800 } } };
	const at = (resolution, extras, known = needs) => needsAt(known, { resolution, extra_resolutions: extras });

	assert.equal(at(1024, [768]), needs);
	assert.equal(at(2048, []).vram_mib, 9800);
	assert.equal(at(1024, [2048]).vram_mib, 9800);
	assert.equal(at(2048, [], { ...needs, larger: { 2048: null } }), null);
	assert.deepEqual(at(1024, [], { vram_mib: 9000 }), { vram_mib: 9000 });
	assert.equal(needsAt(null, OPTIONS), null);
	assert.equal(needsAt(needs, null), needs);
});

test('a size above the one that was timed is said to be estimated', () => {
	const note = (options) => sourceNote(estimateRun(options, TIMING), options, TIMING, 'GeForce RTX 4070 Ti');

	assert.match(note({ ...OPTIONS, resolution: 2048 }), /The time at 2048 pixels is estimated from the number of pixels\.$/);
	assert.doesNotMatch(note(OPTIONS), /number of pixels/);
});
