import { test } from 'node:test';
import assert from 'node:assert/strict';
import { emptySession, foldSession, runStages, shortTimeLeft, timeLeftText } from './stages.js';

const BASE = Date.UTC(2026, 11, 18, 10, 0, 0) / 1000;
const at = (seconds) => new Date((BASE + seconds) * 1000).toISOString();
const started = (seconds, resumed = null) => ({ type: 'started', ts: at(seconds), resumed_step: resumed, device: 'cuda' });
const phase = (seconds, name) => ({ type: 'phase', ts: at(seconds), phase: name });
const count = (seconds, name, done, total) => ({ type: 'count', ts: at(seconds), phase: name, done, total });
const progress = (seconds, step, eta) => ({ type: 'progress', ts: at(seconds), step, total: 100, eta_s: eta });
const finished = (seconds, status, step) => ({ type: 'finished', ts: at(seconds), status, step });
const config = (fields = {}) => ({
	training: { max_steps: 100, ...fields.training },
	samples: { every_steps: 40, prompts: ['a', 'b'], ...fields.samples },
	memory_preset: { measured: { steps_per_second: [0.2, 0.3] } }
});
const session = (events) => events.reduce(foldSession, emptySession());
const plan = (events, now, fields, live = true) => runStages(session(events), config(fields), BASE + now, live);
const brief = (stage) => [stage.key, stage.state, stage.detail];
const START = [started(0), phase(1, 'caching_text'), count(2, 'caching_text', 0, 4)];

test('without samples before training the run lists no baseline stage, and the profile names the sample stages', () => {
	const kept = plan(START, 3, { samples: { profile: 'faithful' } }).stages;
	const left = plan(START, 3, { samples: { at_start: false } }).stages;

	assert.deepEqual(kept.filter((stage) => stage.key === 'baseline' || stage.key === 'final').map((stage) => stage.label), ['Samples before training (Faithful)', 'Last samples (Faithful)']);
	assert.deepEqual(left.map((stage) => stage.key), ['captions', 'images', 'model', 'training', 'final']);
	assert.deepEqual(kept.filter((stage) => stage.key !== 'baseline' && stage.key !== 'final').map((stage) => stage.label), ['Encoding the captions', 'Preparing the images', 'Loading the base model', 'Training']);
});

test('a run that just started lists every stage waiting except the captions, counted against their total', () => {
	const result = plan(START, 3);

	assert.deepEqual(result.stages.map(brief), [
		['captions', 'active', '0 of 4 texts'],
		['images', 'waiting', ''],
		['model', 'waiting', ''],
		['baseline', 'waiting', ''],
		['training', 'waiting', ''],
		['final', 'waiting', '']
	]);
	assert.deepEqual(result.stages.map((stage) => stage.label), [
		'Encoding the captions', 'Preparing the images', 'Loading the base model', 'Samples before training', 'Training', 'Last samples'
	]);
	assert.equal(result.stages[0].fraction, 0);
	assert.equal(result.left, 400);
	assert.deepEqual(result.unknown, [
		'Encoding the captions', 'Preparing the images', 'Loading the base model', 'Samples before training', 'Samples during training', 'Last samples'
	]);
});

test('a counted stage takes its pace from the items done since it counted zero', () => {
	const result = plan([...START, count(12, 'caching_text', 1, 4), count(22, 'caching_text', 2, 4)], 25);

	assert.deepEqual(brief(result.stages[0]), ['captions', 'active', '2 of 4 texts']);
	assert.equal(result.stages[0].fraction, 0.5);
	assert.equal(result.stages[0].left, 20);
	assert.equal(result.left, 420);
});

test('a stage done tells how long it took, and a cache already complete says so', () => {
	const events = [
		...START, count(12, 'caching_text', 4, 4),
		phase(13, 'caching_latents'), count(13, 'caching_latents', 0, 0),
		phase(14, 'training')
	];
	const result = plan(events, 20);

	assert.deepEqual(result.stages.slice(0, 3).map(brief), [
		['captions', 'done', '4 texts in 12 s'],
		['images', 'done', 'Already prepared'],
		['model', 'active', 'Running for 6 s']
	]);
	assert.equal(result.stages[2].fraction, null);
	assert.deepEqual(result.unknown, ['Loading the base model', 'Samples before training', 'Samples during training', 'Last samples']);
});

const TRAINING = [
	...START, count(12, 'caching_text', 4, 4),
	phase(13, 'caching_latents'), count(13, 'caching_latents', 0, 2), count(23, 'caching_latents', 2, 2),
	phase(25, 'training'),
	phase(85, 'sampling'), count(90, 'sampling', 0, 2), count(150, 'sampling', 1, 2), count(210, 'sampling', 2, 2),
	phase(211, 'training')
];

test('once the samples before training are drawn their pace counts for every later sampling', () => {
	const result = plan([...TRAINING, progress(221, 1, 400)], 231);

	assert.deepEqual(result.stages.map(brief), [
		['captions', 'done', '4 texts in 12 s'],
		['images', 'done', '2 images in 12 s'],
		['model', 'done', 'Took 1 min 0 s'],
		['baseline', 'done', '2 images in 2 min 6 s'],
		['training', 'active', 'Step 1 of 100'],
		['final', 'waiting', '']
	]);
	assert.equal(result.stages[4].left, 390 + 2 * 2 * 60);
	assert.equal(result.stages[5].left, 120);
	assert.equal(result.left, 390 + 240 + 120);
	assert.deepEqual(result.unknown, []);
});

test('the training before its first step is estimated from the measured speed of the base model', () => {
	const result = plan(TRAINING, 215);

	assert.deepEqual(brief(result.stages[4]), ['training', 'waiting', '']);
	assert.equal(result.stages[4].left, 100 / 0.25 + 240);
});

test('a run that preserves the class word is estimated slower before its first step', () => {
	const slow = { ...config({ training: { preservation: 1, preservation_every: 2 } }), memory_preset: { measured: { steps_per_second: [0.2, 0.3], preservation_slowdown: 2 } } };
	const result = runStages(session(TRAINING), slow, BASE + 215, true);

	assert.equal(result.stages[4].left, (100 / 0.25) * 1.5 + 240);
});

test('a run at two sizes is estimated faster before its first step, by the pixels it trains', () => {
	const measured = { steps_per_second: [0.2, 0.3], pixels: 1048576 };
	const left = (buckets) => runStages(session(TRAINING), { ...config(), buckets, memory_preset: { measured } }, BASE + 215, true).stages[4].left;

	assert.equal(left({ area: 1048576 }), 100 / 0.25 + 240);
	assert.equal(left({ area: 1048576, extra_areas: [589824] }), (100 / 0.25) * 0.78125 + 240);
});

test('samples drawn during training show in the training stage with their count and hold the training countdown', () => {
	const events = [...TRAINING, progress(221, 40, 300), phase(222, 'sampling'), count(223, 'sampling', 0, 2), count(283, 'sampling', 1, 2)];
	const result = plan(events, 293);

	assert.deepEqual(brief(result.stages[4]), ['training', 'active', 'Step 40 of 100, drawing samples 1 of 2']);
	assert.equal(result.stages[4].fraction, 0.4);
	assert.equal(result.stages[4].left, 300 - 1 + 60 + 120);
});

test('the last samples follow the last step and end the run as done', () => {
	const events = [...TRAINING, progress(221, 100, 0), phase(222, 'sampling'), count(223, 'sampling', 0, 2), count(283, 'sampling', 1, 2)];
	const active = plan(events, 290);

	assert.deepEqual(active.stages.slice(4).map(brief), [['training', 'done', 'Step 100 of 100'], ['final', 'active', '1 of 2 images']]);
	assert.equal(active.left, 60);
	const done = plan([...events, count(343, 'sampling', 2, 2), finished(344, 'done', 100)], 400, {}, false);
	assert.deepEqual(done.stages.slice(4).map(brief), [['training', 'done', 'Step 100 of 100'], ['final', 'done', '2 images in 2 min 2 s']]);
	assert.equal(done.left, null);
});

test('a resumed run has no samples before training and counts its steps from the resumed one', () => {
	const result = plan([started(0, 60), phase(1, 'caching_text'), count(1, 'caching_text', 0, 0), phase(2, 'caching_latents'), count(2, 'caching_latents', 0, 0), phase(3, 'training')], 5);

	assert.deepEqual(result.stages.map((stage) => stage.key), ['captions', 'images', 'model', 'training', 'final']);
	assert.equal(result.stages[3].left, 40 / 0.25);
	assert.deepEqual(result.unknown, ['Loading the base model', 'Samples during training', 'Last samples']);
});

test('a run without samples lists no sampling stage and needs no sampling pace', () => {
	const result = plan([...START, count(12, 'caching_text', 4, 4)], 12, { samples: { every_steps: 0 } });

	assert.deepEqual(result.stages.map((stage) => stage.key), ['captions', 'images', 'model', 'training']);
});

test('the base model has loaded once the first step is reported, and a cache found complete is prepared at once', () => {
	const events = [
		started(0), phase(1, 'caching_text'), count(2, 'caching_text', 0, 0),
	];
	const empty = plan(events, 3, { samples: { every_steps: 0 } });
	assert.deepEqual(brief(empty.stages[0]), ['captions', 'active', 'Already prepared']);
	assert.deepEqual([empty.stages[0].fraction, empty.stages[0].left], [1, 0]);
	const trained = plan([...events, phase(4, 'caching_latents'), count(4, 'caching_latents', 0, 0), phase(5, 'training'), progress(35, 1, 300), progress(40, 2, 290)], 41, { samples: { every_steps: 0 } });
	assert.deepEqual(trained.stages.slice(2).map(brief), [['model', 'done', 'Took 30 s'], ['training', 'active', 'Step 2 of 100']]);
	assert.equal(trained.left, 289);
});

test('a run that is no longer live has no time left and its unfinished stage is stopped', () => {
	const result = plan([...START, count(12, 'caching_text', 1, 4), finished(13, 'stopped', 0)], 20, {}, false);

	assert.deepEqual(brief(result.stages[0]), ['captions', 'stopped', '1 of 4 texts']);
	assert.equal(result.stages[1].state, 'waiting');
	assert.equal(result.left, null);
	assert.deepEqual(result.unknown, []);
	assert.deepEqual(result.stages.map((stage) => stage.left), [null, null, null, null, null, null]);
});

test('a new start forgets the stages of the session before but keeps its sampling pace', () => {
	const events = [...TRAINING, progress(221, 10, 400), finished(230, 'stopped', 10), started(300, 10), phase(301, 'caching_text')];
	const result = plan(events, 302);

	assert.deepEqual(result.stages.map(brief).slice(0, 2), [['captions', 'active', 'Starting'], ['images', 'waiting', '']]);
	assert.equal(result.stages.at(-1).left, 120);
});

test('events out of place or broken leave the session as it was', () => {
	const before = session(START);

	for (const event of [null, { type: 'count', ts: at(5), phase: 'caching_latents', done: 1, total: 2 }, { type: 'count', ts: at(5), phase: 'caching_text', done: '1', total: 4 }, { type: 'phase', ts: 'never', phase: 'training' }, { type: 'gossip' }]) {
		assert.deepEqual(foldSession(before, event), before);
	}
	assert.deepEqual(runStages(emptySession(), null, BASE, true), { stages: [], left: null, unknown: [] });
});

test('the time left is told plainly, as a floor while some stages cannot be estimated yet', () => {
	assert.equal(timeLeftText({ left: 750, unknown: [] }), 'About 12 min 30 s left');
	assert.equal(timeLeftText({ left: 400, unknown: ['Loading the base model', 'Last samples'] }), 'At least 6 min 40 s left. Not counted yet: loading the base model, last samples');
	assert.equal(timeLeftText({ left: 0, unknown: ['Encoding the captions'] }), 'Time left not known yet. Not counted yet: encoding the captions');
	assert.equal(timeLeftText({ left: 0, unknown: [] }), 'Almost done');
	assert.equal(timeLeftText({ left: null, unknown: [] }), '');
});

test('the short time left says about, at least or almost done, without naming what is not counted', () => {
	assert.equal(shortTimeLeft({ left: 7200, unknown: [] }), 'About 2 h 0 min left');
	assert.equal(shortTimeLeft({ left: 7200, unknown: ['Training'] }), 'At least 2 h 0 min left');
	assert.equal(shortTimeLeft({ left: 0, unknown: ['Training'] }), 'Time left not known yet');
	assert.equal(shortTimeLeft({ left: 0, unknown: [] }), 'Almost done');
});
