import { test } from 'node:test';
import assert from 'node:assert/strict';
import { periodsBody, resumeBody, sampleBody, settingsForm, steerActions } from './steer.js';

const STATES = ['queued', 'preparing', 'caching', 'training', 'yielded', 'interrupted', 'selecting', 'exporting', 'done', 'failed', 'cancelled'];
const CONFIG = { training: { max_steps: 1800 }, checkpoints: { every_steps: 300 }, samples: { every_steps: 150 }, optimizer: { lr: 0.0001 } };
const run = (fields) => ({ id: 'r1', state: 'training', intent: null, config: CONFIG, ...fields });

test('checkpoints and samples on demand are offered while the run runs with no end asked, the periods until training is over', () => {
	const offered = Object.fromEntries(STATES.map((state) => [state, steerActions(run({ state }))]));

	assert.deepEqual(offered, {
		queued: { now: false, periods: true },
		preparing: { now: true, periods: true },
		caching: { now: true, periods: true },
		training: { now: true, periods: true },
		yielded: { now: false, periods: true },
		interrupted: { now: false, periods: true },
		selecting: { now: false, periods: false },
		exporting: { now: false, periods: false },
		done: { now: false, periods: false },
		failed: { now: false, periods: false },
		cancelled: { now: false, periods: false }
	});
	assert.deepEqual(steerActions(run({ intent: 'stop' })), { now: false, periods: true });
	assert.deepEqual(steerActions(null), { now: false, periods: false });
});

test('the settings form starts from the stored periods and learning rate', () => {
	assert.deepEqual(settingsForm(run({})), { checkpoint_every: 300, sample_every: 150, learning_rate: 0.0001 });
	assert.deepEqual(settingsForm(run({ config: {} })), { checkpoint_every: null, sample_every: null, learning_rate: null });
	assert.deepEqual(settingsForm(null), { checkpoint_every: null, sample_every: null, learning_rate: null });
});

test('the periods sent are those filled in, an empty field keeps the stored value', () => {
	assert.deepEqual(periodsBody({ checkpoint_every: 100, sample_every: 0, learning_rate: 1 }), { checkpoint_every: 100, sample_every: 0 });
	assert.deepEqual(periodsBody({ checkpoint_every: null, sample_every: undefined }), {});
	assert.deepEqual(periodsBody({ checkpoint_every: '', sample_every: 50 }), { sample_every: 50 });
});

test('a resume sends the learning rate only when one is filled in', () => {
	assert.deepEqual(resumeBody({ learning_rate: 0.0002 }), { learning_rate: 0.0002 });
	assert.deepEqual(resumeBody({ learning_rate: 0 }), { learning_rate: 0 });
	assert.equal(resumeBody({ learning_rate: null }), undefined);
	assert.equal(resumeBody({ learning_rate: '' }), undefined);
	assert.equal(resumeBody(null), undefined);
});

test('a sample asked with a prompt sends it trimmed, without one asks for the prompts of the run', () => {
	assert.deepEqual(sampleBody('  zxq woman, laughing '), { prompt: 'zxq woman, laughing' });
	assert.deepEqual(sampleBody('   '), {});
	assert.deepEqual(sampleBody(undefined), {});
});
