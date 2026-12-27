import { test } from 'node:test';
import assert from 'node:assert/strict';
import { OPTION_NAMES, boundNote, extraSides, fitToSteps, isExtra, loweredNotes, optionSummaries, optionsOf, toggleExtra, withResolution } from './runForm.js';

const SETTLED = {
	rank: 16,
	alpha: 16,
	learning_rate: 0.0001,
	max_steps: 2000,
	resolution: 1024,
	upscale: false,
	scheduler: 'cosine',
	warmup_steps: 100,
	seed: 4242,
	checkpoint_every: 250,
	sample_every: 250,
	sample_quality: 'faithful',
	samples_at_start: true,
	sample_side: 1024,
	sample_prompts: ['ann woman, portrait', 'ann woman, full body'],
	images_per_prompt: 1,
	anchor_weight: 0,
	rank_floor: 0,
	face_weight: 1,
	weight_on_face: 1,
	preservation: 0,
	preservation_every: 1,
	ema_decay: 0,
	extra_resolutions: [],
	caption_dropout: 0,
	lora_kind: 'lora'
};

test('the advanced options are the options of the server, in a fixed order', () => {
	assert.deepEqual(OPTION_NAMES, ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'upscale', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', 'sample_quality', 'samples_at_start', 'sample_side', 'sample_prompts', 'images_per_prompt', 'anchor_weight', 'rank_floor', 'face_weight', 'weight_on_face', 'preservation', 'preservation_every', 'ema_decay', 'extra_resolutions', 'caption_dropout', 'lora_kind']);
});

test('before any check no option is sent, so the server settles every one', () => {
	assert.deepEqual(optionsOf(null), {});
});

test('steps below a period bring that period down to the steps and say which ones, a lower or empty one stays', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 100, checkpoint_every: 250, sample_every: 60 };

	assert.deepEqual(fitToSteps(form), { form: { ...form, warmup_steps: 60, checkpoint_every: 60 }, lowered: ['warmup_steps', 'checkpoint_every'] });
	const off = { ...SETTLED, max_steps: 60, warmup_steps: 0, checkpoint_every: 20, sample_every: 0 };
	assert.deepEqual(fitToSteps(off), { form: off, lowered: [] });
	for (const steps of [null, 0, 2.5, -4]) {
		const unread = { ...SETTLED, max_steps: steps, checkpoint_every: 250 };
		assert.deepEqual(fitToSteps(unread), { form: unread, lowered: [] });
	}
});

test('a lowered note stays only while the field still holds the step count', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 60, checkpoint_every: 20, sample_every: 60 };
	assert.deepEqual(loweredNotes(['warmup_steps', 'checkpoint_every', 'sample_every'], form), ['warmup_steps', 'sample_every']);
	assert.deepEqual(loweredNotes(['sample_every'], { ...form, sample_every: '60' }), ['sample_every']);
	assert.deepEqual(loweredNotes(['sample_every'], { ...form, max_steps: 80 }), []);
	assert.deepEqual(loweredNotes([], form), []);
});

test('the fields bounded by the step count always have a note line, so lowering one does not move the form', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 60, checkpoint_every: 20, sample_every: 60 };
	const lowered = ['warmup_steps', 'checkpoint_every', 'sample_every', 'seed'];

	assert.equal(boundNote('warmup_steps', lowered, form), 'Lowered to 60, the number of steps.');
	assert.equal(boundNote('sample_every', lowered, form), 'Lowered to 60, the number of steps.');
	assert.equal(boundNote('checkpoint_every', lowered, form), 'At most the number of steps.');
	assert.equal(boundNote('sample_every', [], form), 'At most the number of steps.');
	for (const name of ['seed', 'max_steps', 'rank']) assert.equal(boundNote(name, lowered, { ...form, seed: 60, rank: 60 }), '', name);
});

test('the extra training sizes offered leave out the chosen resolution', () => {
	assert.deepEqual(extraSides([512, 768, 1024], { resolution: 1024 }), [512, 768]);
	assert.deepEqual(extraSides(undefined, { resolution: 1024 }), []);
});

test('ticking an extra size adds it largest first, unticking removes it, and a form without the list reads as empty', () => {
	const form = { resolution: 1024, extra_resolutions: [512] };
	assert.deepEqual(toggleExtra(form, 768, true).extra_resolutions, [768, 512]);
	assert.deepEqual(toggleExtra(form, 512, false).extra_resolutions, []);
	assert.deepEqual(toggleExtra({ resolution: 1024 }, 768, true).extra_resolutions, [768]);
	assert.equal(isExtra(form, 512), true);
	assert.equal(isExtra({}, 512), false);
	assert.deepEqual(form.extra_resolutions, [512]);
});

test('choosing a resolution that was ticked as an extra size drops it from the extras', () => {
	assert.deepEqual(withResolution({ resolution: 768, extra_resolutions: [768, 512] }).extra_resolutions, [512]);
	assert.deepEqual(withResolution({ resolution: 768 }).extra_resolutions, []);
});

test('each group of settings is summed up in one line that follows the form', () => {
	const form = { max_steps: 900, resolution: 1024, extra_resolutions: [768], sample_every: 300, sample_prompts: ['a', 'b'], images_per_prompt: 1, rank: 16, learning_rate: 0.0001 };

	assert.deepEqual(optionSummaries(form), { steps: '900 at 1024 and 768 px', samples: '2 images every 300 steps', expert: 'rank 16, rate 0.0001' });
	assert.equal(optionSummaries({ ...form, sample_prompts: ['a', ' '] }).samples, '1 image every 300 steps');
	assert.equal(optionSummaries({ ...form, images_per_prompt: 3 }).samples, '6 images every 300 steps');
	assert.equal(optionSummaries({ ...form, sample_every: 0 }).samples, 'none');
});
