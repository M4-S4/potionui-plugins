import { test } from 'node:test';
import assert from 'node:assert/strict';
import { originNote, startGroups, startOrigin, withOrigin } from './startFrom.js';

const OPTIONS = { rank: 16, alpha: 16, lora_kind: 'lora', scheduler: 'constant_with_warmup', warmup_steps: 50 };
const run = (id, base, extra = {}) => ({
	run_id: id,
	dataset: 'Portraits',
	base_model_id: base,
	finished_at: '2026-12-18 21:40:00',
	options: OPTIONS,
	checkpoints: [{ id: `${id}-300`, step: 300, merged: false }, { id: `${id}-merged`, step: 900, merged: true }, { id: `${id}-900`, step: 900, merged: false }],
	...extra
});
const SOURCES = [run('r1', 'm1'), run('r2', 'm2'), run('r3', 'm1', { dataset: null, finished_at: null })];
const day = (date) => date.toISOString().slice(0, 10);

test('the LoRAs offered are those trained on the chosen base model, the last step first and the merged one last', () => {
	assert.deepEqual(startGroups(SOURCES, 'm1', day), [
		{ id: 'r1', label: 'Portraits, 2026-12-18', checkpoints: [{ id: 'r1-900', label: 'Step 900' }, { id: 'r1-300', label: 'Step 300' }, { id: 'r1-merged', label: 'Merged, up to step 900' }] },
		{ id: 'r3', label: 'A removed dataset', checkpoints: [{ id: 'r3-900', label: 'Step 900' }, { id: 'r3-300', label: 'Step 300' }, { id: 'r3-merged', label: 'Merged, up to step 900' }] }
	]);
	assert.deepEqual(startGroups(SOURCES, '', day), []);
	assert.deepEqual(startGroups(null, 'm1', day), []);
});

test('a chosen LoRA goes into the plan, and out of it once another base model is chosen', () => {
	const plan = { models: { denoiser: 'm1' } };
	const origin = startOrigin(SOURCES, 'm1', 'r1-300');

	assert.deepEqual(withOrigin(plan, origin), { ...plan, start_from: { run_id: 'r1', checkpoint_id: 'r1-300' } });
	assert.deepEqual(origin.options, OPTIONS);
	assert.equal(withOrigin(plan, startOrigin(SOURCES, 'm2', 'r1-300')), plan);
	assert.equal(startOrigin(SOURCES, 'm1', ''), null);
	assert.equal(withOrigin(null, origin), null);
});

test('a run tells the LoRA it started from', () => {
	assert.equal(originNote({ lora: { init: { run_id: 'r1', step: 900 } } }), 'This run started from the LoRA of an earlier run, at its step 900.');
	assert.equal(originNote({ lora: { rank: 16 } }), '');
	assert.equal(originNote(undefined), '');
});
