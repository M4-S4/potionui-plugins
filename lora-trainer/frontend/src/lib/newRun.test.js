import { test } from 'node:test';
import assert from 'node:assert/strict';
import { OPTION_NAMES, checked, isStale, launchBody, launchReady, optionsOf, readBaseModels, refusedFindings } from './newRun.js';

const PLAN = { models: { denoiser: 'm1', text_encoder: 't1', vae: 'v1' } };
const SETTLED = {
	rank: 16,
	alpha: 16,
	learning_rate: 0.0001,
	max_steps: 2000,
	resolution: 1024,
	scheduler: 'cosine',
	warmup_steps: 100,
	seed: 4242,
	checkpoint_every: 250,
	sample_every: 250,
	sample_prompts: ['ann woman, portrait', 'ann woman, full body']
};
const ANSWER = { can_launch: true, findings: [], options: SETTLED, estimate: { text_cache: 1, total: 3 * 1024 ** 3 }, free_bytes: 120 * 1024 ** 3 };
const NO_PRESET = 'No memory profile was measured for this file format yet';

test('the advanced options are the eleven options of the server, in a fixed order', () => {
	assert.deepEqual(OPTION_NAMES, ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', 'sample_prompts']);
});

test('base models keep the order and names of the core, only those the server offers, with their memory profile', () => {
	const core = [
		{ id: 'm1', label: 'moss-int8.safetensors' },
		{ id: 'm2', label: 'other.safetensors' },
		{ id: 'm3', label: 'moss-bf16.safetensors' }
	];
	const data = {
		family: 'moss_image',
		models: [
			{ model_id: 'm3', format: 'bf16', memory_preset: null },
			{ model_id: 'm1', format: 'int8_convrot', memory_preset: 'moss-int8-12gb' }
		],
		choices: { resolution: [512, 768, 1024], scheduler: ['constant', 'cosine'] }
	};

	assert.deepEqual(readBaseModels(core, data), {
		models: [
			{ id: 'm1', label: 'moss-int8.safetensors', preset: 'moss-int8-12gb', reason: '' },
			{ id: 'm3', label: 'moss-bf16.safetensors', preset: null, reason: NO_PRESET }
		],
		choices: { resolution: [512, 768, 1024], scheduler: ['constant', 'cosine'] }
	});
});

test('a base model answer that cannot be read offers nothing', () => {
	const core = [{ id: 'm1', label: 'm1' }];

	assert.deepEqual(readBaseModels(core, null), { models: [], choices: { resolution: [], scheduler: [] } });
	assert.deepEqual(readBaseModels(core, { models: 'm1', choices: { resolution: '1024', scheduler: null } }), { models: [], choices: { resolution: [], scheduler: [] } });
	assert.deepEqual(readBaseModels(core, { models: [null, { model_id: 'm1', memory_preset: '' }] }).models, [{ id: 'm1', label: 'm1', preset: null, reason: NO_PRESET }]);
});

test('before any check no option is sent, so the server settles every one', () => {
	assert.deepEqual(optionsOf(null), {});
});

test('a check loads the settled options into the form, prompts one per line', () => {
	const check = checked(PLAN, ANSWER);

	assert.deepEqual(check.form, { ...SETTLED, sample_prompts: 'ann woman, portrait\nann woman, full body' });
	assert.equal(check.canLaunch, true);
	assert.deepEqual(check.disk, { needed: '3.0 GB', free: '120.0 GB' });
});

test('the form sends its options in the order of the server, prompts trimmed and without blank lines', () => {
	const form = { ...checked(PLAN, ANSWER).form, rank: 32, sample_prompts: '  ann woman, smiling \n\n \nann woman, outdoors' };

	assert.deepEqual(optionsOf(form), { ...SETTLED, rank: 32, sample_prompts: ['ann woman, smiling', 'ann woman, outdoors'] });
	assert.deepEqual(Object.keys(optionsOf(form)), OPTION_NAMES);
});

test('launching sends the dataset, the models and the options exactly as the server settled them', () => {
	const check = checked(PLAN, { ...ANSWER, options: { ...SETTLED, sample_prompts: [' ann woman '] } });

	assert.deepEqual(launchBody('d1', check), { dataset_id: 'd1', models: PLAN.models, options: { ...SETTLED, sample_prompts: [' ann woman '] } });
});

test('launch is ready only after a check that can launch, while nothing changed', () => {
	const check = checked(PLAN, ANSWER);

	assert.equal(launchReady(check, PLAN, check.form), true);
	assert.equal(isStale(check, PLAN, check.form), false);
	assert.equal(launchReady(null, PLAN, check.form), false);
	assert.equal(launchReady(checked(PLAN, { ...ANSWER, can_launch: 'yes' }), PLAN, check.form), false);
	assert.equal(launchReady(check, null, check.form), false);
});

test('changing a model or an option after a check makes it stale', () => {
	const check = checked(PLAN, ANSWER);
	const otherVae = { models: { ...PLAN.models, vae: 'v2' } };

	for (const [plan, form] of [
		[otherVae, check.form],
		[PLAN, { ...check.form, seed: 1 }],
		[PLAN, { ...check.form, sample_prompts: 'ann woman, portrait' }],
		[null, check.form]
	]) {
		assert.equal(isStale(check, plan, form), true);
		assert.equal(launchReady(check, plan, form), false);
	}
	assert.equal(isStale(null, PLAN, check.form), false);
});

test('a check answer without options or without an estimate cannot launch and shows no disk figures', () => {
	const blocked = checked(PLAN, { can_launch: false, findings: [], options: SETTLED, estimate: null, free_bytes: null });
	const broken = checked(PLAN, { can_launch: true, findings: [], options: null, estimate: ANSWER.estimate, free_bytes: ANSWER.free_bytes });

	assert.equal(blocked.disk, null);
	assert.equal(broken.form, null);
	assert.equal(broken.canLaunch, false);
	assert.equal(checked(PLAN, { ...ANSWER, free_bytes: '1' }).disk, null);
	assert.equal(checked(PLAN, { ...ANSWER, options: [] }).form, null);
	assert.deepEqual(optionsOf(checked(PLAN, { ...ANSWER, options: { rank: 4 } }).form).sample_prompts, []);
});

test('a launch refused by the checks shows the blocking findings it lists, any other refusal none', () => {
	const items = [{ id: 'a' }, { id: 'b' }];
	const blocking = [
		{ code: 'too_few_images', severity: 'blocking', message: 'Add images', item_id: null },
		{ code: 'empty_caption', severity: 'blocking', message: 'Write a caption', item_id: 'b' }
	];

	assert.deepEqual(refusedFindings({ code: 'preflight_failed', message: 'See the findings.', status: 400, items: blocking }, items), {
		canLaunch: false,
		blocking: { global: ['Add images'], images: [{ itemId: 'b', position: 2, messages: ['Write a caption'] }] },
		warnings: { global: [], images: [] }
	});
	assert.equal(refusedFindings({ code: 'invalid_option', message: 'rank: a whole number from 1 to 128', status: 400, items: ['rank'] }, items), null);
	assert.deepEqual(refusedFindings({ code: 'preflight_failed', message: 'x', status: 400 }, items).blocking, { global: [], images: [] });
});
