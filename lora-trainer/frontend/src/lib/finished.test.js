import { test } from 'node:test';
import assert from 'node:assert/strict';
import { coverSample, finishedCard, readFinished, showAllLabel, trainedOn } from './finished.js';

const run = (id, state, extra = {}) => ({ id, state, step: 1800, config: { training: { max_steps: 1800 } }, updated_at: '2026-12-18 21:40:00.000000', finished_at: null, base_model: { family: 'MOSS-Image', file: 'moss.safetensors', file_size: 9 * 1024 ** 3 }, ...extra });

test('the finished trainings read keep the total, the runs and how many more there are', () => {
	const read = readFinished({ total: 7, runs: [run('r1', 'selecting'), null, { id: 3 }, run('r2', 'done')] });

	assert.equal(read.total, 7);
	assert.deepEqual(read.runs.map((entry) => entry.id), ['r1', 'r2']);
	assert.equal(read.more, 5);
	assert.deepEqual(readFinished(undefined), { total: 0, runs: [], more: 0 });
});

test('a finished card names its number of steps and whether it waits for an export', () => {
	const waiting = finishedCard(run('r1', 'selecting'));
	assert.equal(waiting.steps, '1800 steps');
	assert.equal(waiting.file, 'moss.safetensors');
	assert.equal(waiting.badge, 'To export');
	assert.equal(waiting.exported, false);
	assert.equal(waiting.when.label, 'Finished');
	assert.ok(waiting.when.date instanceof Date);

	const exported = finishedCard(run('r2', 'done', { finished_at: '2026-12-17 19:12:00.000000' }));
	assert.equal(exported.badge, 'Exported');
	assert.equal(exported.when.label, 'Exported');
	assert.equal(exported.exported, true);

	assert.equal(finishedCard(run('r3', 'exporting')).badge, 'Exporting');
	assert.equal(finishedCard(run('r5', 'done', { step: 321 })).steps, '321 of 1800 steps');
	assert.equal(finishedCard(run('r4', 'selecting', { config: null })).steps, '');
});

const RESULT = {
	config: { samples: { prompts: ['p1', 'p2'] } },
	chosen_checkpoint_id: null,
	checkpoints: [
		{ id: 'c3', step: 300, identity_score: 0.21, samples: [{ path: 'samples/step-000300-0.png', prompt_index: 0 }], merged_steps: null },
		{ id: 'c6', step: 600, identity_score: 0.69, samples: [{ path: 'samples/step-000600-0.png', prompt_index: 0 }, { path: 'samples/step-000600-1.png', prompt_index: 1 }], merged_steps: null },
		{ id: 'c4', step: 400, identity_score: null, samples: [], merged_steps: null },
		{ id: 'c5', step: 500, identity_score: 0.66, samples: [], merged_steps: null },
		{ id: 'c2', step: 200, identity_score: 0.1, samples: [], merged_steps: null },
		{ id: 'c1', step: 100, identity_score: 0.05, samples: [], merged_steps: null },
		{ id: 'm', step: 600, identity_score: null, samples: [], merged_steps: [400, 500, 600] }
	]
};

test('a training names the model it was trained on with its size, and says when that file is gone', () => {
	assert.deepEqual(trainedOn(run('r1', 'done')), { family: 'MOSS-Image', file: 'moss.safetensors', size: '9.0 GB' });
	const gone = trainedOn(run('r1', 'done', { base_model: { family: 'Anima', file: null, file_size: null } }));
	assert.equal(gone.family, 'Anima');
	assert.match(gone.file, /no longer on the server/);
	assert.equal(gone.size, '');
	assert.equal(trainedOn({}).family, 'Training');
});

test('the cover is a sample of the best checkpoint, else of the first one that has some', () => {
	assert.equal(coverSample(RESULT), 'step-000600-0.png');
	const onlyFirst = { ...RESULT, checkpoints: RESULT.checkpoints.map((entry) => (entry.id === 'c3' ? entry : { ...entry, samples: [] })) };
	assert.equal(coverSample(onlyFirst), 'step-000300-0.png');
	assert.equal(coverSample({ checkpoints: [] }), null);
});

test('the show all button says how many more trainings it opens', () => {
	assert.equal(showAllLabel(2), 'Show all (2 more)');
	assert.equal(showAllLabel(1), 'Show all (1 more)');
});
