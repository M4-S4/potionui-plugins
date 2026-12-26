import { test } from 'node:test';
import assert from 'node:assert/strict';
import { runFacts } from './runFacts.js';

const RUN = {
	base_model: { family: 'MOSS-Image', file: 'moss.safetensors', file_size: 1024 ** 3 },
	config: {
		seed: 7,
		buckets: { area: 1024 ** 2, extra_areas: [768 ** 2] },
		samples: { every_steps: 300, prompts: ['a', 'a', 'b', 'b'] },
		lora: { rank: 16, alpha: 16 },
		optimizer: { lr: 0.0001 },
		training: { max_steps: 900 }
	}
};

test('the facts of a run name its model, its steps, its samples and its expert settings', () => {
	assert.deepEqual(Object.fromEntries(runFacts(RUN)), {
		Model: 'moss.safetensors · 1.0 GB',
		Steps: '900 at 1024 and 768 px',
		'Sample images': '4 images every 300 steps',
		Expert: 'LoRA, rank 16, alpha 16, rate 0.0001',
		Seed: '7'
	});
});

test('the preservation and the averaging are listed only when the run used them, and a run without samples says so', () => {
	const facts = (training, samples) => Object.fromEntries(runFacts({ ...RUN, config: { ...RUN.config, training, samples } }));

	assert.equal(facts({ max_steps: 9, preservation: 1 }).Preservation, 'weight 1');
	assert.equal(facts({ max_steps: 9, preservation: 1, preservation_every: 3 }).Preservation, 'weight 1, every 3 steps');
	assert.equal(facts({ max_steps: 9, ema_decay: 0.98 })['Weight averaging'], '0.98');
	assert.equal('Weight averaging' in facts({ max_steps: 9 }), false);
	assert.equal(facts({ max_steps: 9 }, { every_steps: 0, prompts: ['a'] })['Sample images'], 'none');
	assert.deepEqual(runFacts({}), []);
});
