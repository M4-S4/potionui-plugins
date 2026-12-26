import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkRecord, checked, isStale, launchBody, launchReady, launchStatus, refusedFindings, restoreCheck, savedChecks, startOf, verdictOf } from './runCheck.js';
import { OPTION_NAMES, optionsOf } from './runForm.js';

const PLAN = { models: { denoiser: 'm1', text_encoder: 't1', vae: 'v1' } };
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
const ANSWER = { can_launch: true, findings: [], options: SETTLED, estimate: { text_cache: 1, total: 3 * 1024 ** 3 }, free_bytes: 120 * 1024 ** 3 };

test('a check loads the settled options into the form, one field per prompt', () => {
	const check = checked(PLAN, ANSWER);

	assert.deepEqual(check.form, SETTLED);
	assert.equal(check.canLaunch, true);
	assert.deepEqual(check.disk, { needed: '3.0 GB', free: '120.0 GB' });
});

test('the form sends its options in the order of the server, prompts trimmed, on one line, and without the empty ones', () => {
	const form = { ...checked(PLAN, ANSWER).form, rank: 32, sample_prompts: ['  ann woman,\nsmiling ', ' ', 'ann woman, outdoors'] };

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
		[PLAN, { ...check.form, sample_quality: 'fast' }],
		[PLAN, { ...check.form, sample_prompts: ['ann woman, portrait'] }],
		[null, check.form]
	]) {
		assert.equal(isStale(check, plan, form), true);
		assert.equal(launchReady(check, plan, form), false);
	}
	assert.equal(isStale(null, PLAN, check.form), false);
});

test('excluding, removing, recaptioning or changing the variants of an image after a check makes it stale', () => {
	const items = [
		{ id: 'a', state: 'active', caption: 'ann woman' },
		{ id: 'b', state: 'active', caption: '' }
	];
	const check = checked(PLAN, ANSWER, items);

	assert.equal(launchReady(check, PLAN, check.form, items), true);
	assert.equal(launchReady(check, PLAN, check.form, items.map((item) => ({ ...item }))), true);
	assert.equal(launchReady(check, PLAN, check.form, items.map((item) => ({ ...item, variants: [], styled_captions: {} }))), true);
	assert.equal(launchReady(check, PLAN, check.form, [items[0], { ...items[1], styled_captions: { tags: 'smile' } }]), false);
	for (const changed of [
		[items[0], { ...items[1], state: 'excluded' }],
		[items[0]],
		[items[0], { ...items[1], caption: 'ann woman, smiling' }],
		[items[0], { ...items[1], variants: ['ann woman, seated'] }]
	]) {
		assert.equal(isStale(check, PLAN, check.form, changed), true);
		assert.equal(launchReady(check, PLAN, check.form, changed), false);
	}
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
		captionStyle: 'prose',
		blocking: ['Add images'],
		warnings: [],
		images: [{ itemId: 'b', position: 2, blocking: ['Write a caption'], warnings: [], partners: [], captionPartners: [], caption: true }]
	});
	assert.equal(refusedFindings({ code: 'invalid_option', message: 'rank: a whole number from 1 to 128', status: 400, items: ['rank'] }, items), null);
	assert.deepEqual(refusedFindings({ code: 'preflight_failed', message: 'x', status: 400 }, items).images, []);
});

test('a saved check comes back on the same dataset, models and options, with its findings', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const data = { ...ANSWER, findings: [{ code: 'no_face', severity: 'warning', message: 'No face', item_id: 'a', detail: {} }] };
	const saved = checkRecord(PLAN, data, checked(PLAN, data, items));
	const restored = restoreCheck(saved, items);

	assert.deepEqual(restored.chosen, PLAN.models);
	assert.deepEqual(restored.check, checked(PLAN, data, items));
	assert.equal(launchReady(restored.check, PLAN, restored.check.form, items), true);
	assert.deepEqual(restored.report.images.map((image) => [image.itemId, image.position]), [['a', 1]]);
});

test('a check of a plan with a model family sends the family, goes stale when the family changes and comes back with it', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const twin = { family: 'twin', models: PLAN.models };
	const check = checked(twin, ANSWER, items);
	const restored = restoreCheck(checkRecord(twin, ANSWER, check), items);

	assert.equal(launchBody('d1', check).family, 'twin');
	assert.equal(isStale(check, { ...twin, family: 'moss_image' }, check.form, items), true);
	assert.equal(isStale(check, twin, check.form, items), false);
	assert.equal(restored.family, 'twin');
	assert.equal(launchReady(restored.check, twin, restored.check.form, items), true);
	assert.equal(restoreCheck(checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER, items)), items).family, null);
	assert.equal('family' in launchBody('d1', checked(PLAN, ANSWER)), false);
});

test('a check of a base model in a single file comes back with that file alone', () => {
	const whole = { family: 'sdxl', models: { denoiser: 'm1' } };
	const restored = restoreCheck(checkRecord(whole, ANSWER, checked(whole, ANSWER)), []);

	assert.deepEqual(restored.chosen, { denoiser: 'm1' });
	assert.equal(launchReady(restored.check, whole, restored.check.form), true);
});

test('a check of a run started from a LoRA sends it, goes stale when it changes and comes back with it', () => {
	const from = (id) => ({ ...PLAN, start_from: { run_id: 'r1', checkpoint_id: id } });
	const check = checked(from('c1'), ANSWER);
	const restored = restoreCheck(checkRecord(from('c1'), ANSWER, check), []);

	assert.deepEqual(launchBody('d1', check).start_from, { run_id: 'r1', checkpoint_id: 'c1' });
	assert.equal(isStale(check, from('c2'), check.form), true);
	assert.equal(isStale(check, PLAN, check.form), true);
	assert.equal(isStale(check, from('c1'), check.form), false);
	assert.equal(restored.startFrom, 'c1');
	assert.equal(launchReady(restored.check, from('c1'), restored.check.form), true);
	assert.equal(restoreCheck(checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER)), []).startFrom, '');
	assert.equal('start_from' in launchBody('d1', checked(PLAN, ANSWER)), false);
});

test('a saved check is dropped once an image, a caption or the check itself changed, or when it cannot be read', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const saved = checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER, items));
	const record = JSON.parse(saved);

	assert.equal(restoreCheck(saved, [{ ...items[0], caption: 'ann woman, smiling' }]), null);
	assert.equal(restoreCheck(saved, []), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, data: { ...ANSWER, options: { ...SETTLED, seed: 1 } } }), items), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, chosen: { ...PLAN.models, vae: '' } }), items), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, data: null }), items), null);
	for (const text of [null, '', '{', '[]', 'null', JSON.stringify({ ...record, chosen: 'm1' })]) assert.equal(restoreCheck(text, items), null);
});

test('the saved check of a dataset is kept under its own name, and a storage that refuses is ignored', () => {
	const kept = new Map();
	const storage = { getItem: (name) => kept.get(name) ?? null, setItem: (name, value) => kept.set(name, value), removeItem: (name) => kept.delete(name) };
	const refusing = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('full'); }, removeItem: () => { throw new Error('denied'); } };

	savedChecks.write(storage, 'd1', 'record');
	assert.deepEqual([...kept], [['lora-trainer:check:d1', 'record']]);
	assert.equal(savedChecks.read(storage, 'd1'), 'record');
	assert.equal(savedChecks.read(storage, 'd2'), null);
	savedChecks.forget(storage, 'd1');
	assert.equal(kept.size, 0);
	assert.equal(savedChecks.read(refusing, 'd1'), null);
	assert.doesNotThrow(() => savedChecks.write(refusing, 'd1', 'record'));
	assert.doesNotThrow(() => savedChecks.forget(refusing, 'd1'));
	assert.equal(savedChecks.read(undefined, 'd1'), null);
});

test('a launch later sends the earliest time in UTC and the free-card wait, a launch now sends no start', () => {
	const check = { request: { models: PLAN.models, options: {} } };
	const local = '2026-12-21T02:30';

	assert.equal(startOf({ later: false, at: local, idleMinutes: 15 }), null);
	assert.deepEqual(startOf({ later: true, at: local, idleMinutes: 15 }), { at: new Date(local).toISOString(), idle_minutes: 15 });
	assert.deepEqual(startOf({ later: true, at: '', idleMinutes: 30 }), { at: null, idle_minutes: 30 });
	assert.deepEqual(startOf({ later: true, at: '', idleMinutes: '' }), { at: null, idle_minutes: 0 });
	assert.deepEqual(launchBody('d1', check, { at: null, idle_minutes: 30 }), { dataset_id: 'd1', models: PLAN.models, options: {}, start: { at: null, idle_minutes: 30 } });
	assert.equal('start' in launchBody('d1', check, null), false);
});

test('the verdict tells the refusal first, then what changed, what blocks and what to look at', () => {
	const report = { canLaunch: true };
	const said = (fields) => verdictOf({ refusal: '', stale: false, report: null, flagged: 0, kept: false, ...fields });

	assert.equal(said({}), null);
	assert.deepEqual(said({ refusal: 'No', stale: true, report }), { tone: 'danger', text: 'No' });
	assert.deepEqual(said({ stale: true, report }), { tone: 'warning', text: 'Something changed since the last check. Launch checks again.' });
	assert.deepEqual(said({ report: { canLaunch: false }, flagged: 1 }), { tone: 'danger', text: 'The run cannot start yet. See what to fix on the page.' });
	assert.deepEqual(said({ report, flagged: 1 }), { tone: 'warning', text: 'The run can start, but the check found something to look at on the page.' });
	assert.deepEqual(said({ report }), { tone: 'success', text: 'The check found nothing to fix.' });
	assert.deepEqual(said({ report, kept: true }), { tone: 'success', text: 'Your last check found nothing, and nothing changed since.' });
});

test('the launch bar says what is missing, then that all is ready, then what the check found', () => {
	const ready = { busy: '', verdict: null, counts: { total: 2, active: 2, uncaptioned: 0 }, base: { id: 'm1' } };
	const text = (more) => launchStatus({ ...ready, ...more }).text;

	assert.equal(launchStatus(ready).title, 'Ready to train');
	assert.equal(launchStatus({ ...ready, busy: 'Checking' }).title, 'Checking');
	assert.match(text({ counts: { total: 0, active: 0, uncaptioned: 0 } }), /no image/);
	assert.match(text({ counts: { total: 2, active: 0, uncaptioned: 0 } }), /excluded/);
	assert.match(text({ counts: { total: 2, active: 2, uncaptioned: 1 } }), /^1 image has no caption/);
	assert.equal(launchStatus({ ...ready, base: null }).title, 'Choose a model');
	assert.deepEqual(launchStatus({ ...ready, verdict: { tone: 'danger', text: 'Not enough disk' } }), { title: 'The run cannot start yet', text: 'Not enough disk', tone: 'danger' });
});

test('keeping or marking captions written for another type after a check makes it stale', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman', captioned_for: { prose: 'style' } }];
	const check = checked(PLAN, ANSWER, items);

	assert.equal(isStale(check, PLAN, check.form, [{ ...items[0] }]), false);
	assert.equal(isStale(check, PLAN, check.form, [{ ...items[0], captioned_for: {} }]), true);
});
