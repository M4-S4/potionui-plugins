import { test } from 'node:test';
import assert from 'node:assert/strict';
import { likenessCurve, likenessNote, nextShown, portraitSteps, promptChoices, readLive, shownStep } from './portrait.js';

const CONFIG = { training: { max_steps: 900 }, samples: { every_steps: 300, at_start: true, prompts: ['a', 'b'] } };
const drawn = (step, index = 0) => ({ step, index, name: `${step}-${index}.png` });
const steps = (samples, config = CONFIG, live = true) => portraitSteps(samples, config, 0, live).map(({ step, name }) => [step, name]);

test('a running training shows the samples drawn for the prompt, then the steps still to come', () => {
	assert.deepEqual(steps([drawn(300), drawn(0), drawn(300, 1)]), [[0, '0-0.png'], [300, '300-0.png'], [600, null], [900, null]]);
	assert.deepEqual(steps([]), [[0, null], [300, null], [600, null], [900, null]]);
	assert.deepEqual(steps([], { ...CONFIG, samples: { every_steps: 400, at_start: false } }), [[400, null], [800, null], [900, null]]);
});

test('a stopped training shows only what was drawn, and samples of a free prompt stay out', () => {
	assert.deepEqual(steps([drawn(0), { ...drawn(300), prompt: 'free' }], CONFIG, false), [[0, '0-0.png']]);
	assert.deepEqual(steps([drawn(0)], { training: { max_steps: 900 }, samples: { every_steps: 0 } }), [[0, '0-0.png']]);
});

test('a long run keeps its places few and always shows the last step', () => {
	const shown = steps([drawn(0)], { training: { max_steps: 6000 }, samples: { every_steps: 300 } });

	assert.equal(shown.length, 8);
	assert.deepEqual(shown.at(-1), [6000, null]);
});

test('the portrait shows the step picked when it is drawn, else the newest, and the replay goes forward', () => {
	const shown = portraitSteps([drawn(0), drawn(300)], CONFIG, 0, true);

	assert.equal(shownStep(shown, 0).step, 0);
	assert.equal(shownStep(shown, 600).step, 300);
	assert.equal(shownStep([], null), null);
	assert.equal(nextShown(shown, 0).step, 300);
	assert.equal(nextShown(shown, 300), null);
	assert.deepEqual(promptChoices(CONFIG).map(({ label, prompt }) => [label, prompt]), [['Sample 1', 'a'], ['Sample 2', 'b']]);
});

test('the live answer is read, and a score that is not a number is left out', () => {
	const live = readLive({ step: 12, images: [{ file: 'a.png', item_id: 'i1', times: 3, learning: true }], scores: [{ step: 0, score: 0.2 }, { step: 300, score: null }], scored: true, likeness: 'face' });

	assert.deepEqual(live.images, [{ file: 'a.png', itemId: 'i1', mediaRef: null, times: 3, learning: true }]);
	assert.deepEqual(live.scores, [{ step: 0, score: 0.2 }]);
	assert.deepEqual(readLive(null), { step: null, images: [], scores: [], scored: false, likeness: '' });
});

test('the curve places each score along the whole run, higher scores higher, inside the frame', () => {
	const { path, points } = likenessCurve([{ step: 0, score: 0.2 }, { step: 450, score: 0.6 }], 900, 200, 100);

	assert.deepEqual(points.map(({ x }) => x), [0, 100]);
	assert.ok(points[1].y < points[0].y && points[1].y > 0 && points[0].y < 100);
	assert.match(path, /^M0,.*L100,/);
	assert.equal(points[1].text, '0.60');
	assert.deepEqual(likenessCurve([], 900, 200, 100), { path: '', points: [] });
	assert.ok(Number.isFinite(likenessCurve([{ step: 0, score: 0.5 }], null, 200, 100).points[0].y));
});

test('the note under the curve says what is compared, or why there is no curve', () => {
	const none = { scored: true, scores: [], likeness: 'face' };
	const some = { ...none, scores: [{ step: 0, score: 0.1 }] };

	assert.match(likenessNote(some, true), /faces/);
	assert.match(likenessNote({ ...some, likeness: 'image' }, true), /images of the dataset/);
	assert.match(likenessNote({ ...some, likeness: 'cutout' }, true), /cut out of their background/);
	assert.match(likenessNote(none, true), /after the first samples/);
	assert.match(likenessNote({ ...none, scored: false }, true), /cannot do it/);
	assert.match(likenessNote(none, false), /not followed/);
	assert.match(likenessNote({ ...none, scored: false, likeness: 'judge' }, true), /Results page/);
});
