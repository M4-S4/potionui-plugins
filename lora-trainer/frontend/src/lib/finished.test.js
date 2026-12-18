import { test } from 'node:test';
import assert from 'node:assert/strict';
import { HOME_CHECKPOINTS, finishedCard, homeCheckpoints, previewRow, readFinished, showAllLabel } from './finished.js';

const DATASET = { id: 'd1', name: 'Portrait Ana', recipe: 'character', trigger_word: 'kzeya', class_word: 'woman', cover: { kind: 'library', item_id: 'i1' } };
const run = (id, state, extra = {}) => ({ id, state, step: 1800, config: { training: { max_steps: 1800 } }, updated_at: '2026-12-18 21:40:00.000000', finished_at: null, dataset: DATASET, ...extra });

test('the finished trainings read keep the total, the runs and how many more there are', () => {
	const read = readFinished({ total: 7, runs: [run('r1', 'selecting'), null, { id: 3 }, run('r2', 'done')] });

	assert.equal(read.total, 7);
	assert.deepEqual(read.runs.map((entry) => entry.id), ['r1', 'r2']);
	assert.equal(read.more, 5);
	assert.deepEqual(readFinished(undefined), { total: 0, runs: [], more: 0 });
});

test('a finished card names its dataset, its trigger and whether it waits for an export', () => {
	const waiting = finishedCard(run('r1', 'selecting'));
	assert.equal(waiting.title, 'Portrait Ana');
	assert.equal(waiting.subtitle, 'Character · kzeya woman');
	assert.equal(waiting.badge, 'To export');
	assert.equal(waiting.toExport, true);
	assert.equal(waiting.exported, false);
	assert.deepEqual(waiting.cover, DATASET.cover);
	assert.equal(waiting.when.label, 'Finished');
	assert.ok(waiting.when.date instanceof Date);

	const exported = finishedCard(run('r2', 'done', { finished_at: '2026-12-17 19:12:00.000000' }));
	assert.equal(exported.badge, 'Exported');
	assert.equal(exported.when.label, 'Exported');
	assert.equal(exported.toExport, false);
	assert.equal(exported.exported, true);

	assert.equal(finishedCard(run('r3', 'exporting')).badge, 'Exporting');
	const orphan = finishedCard(run('r4', 'selecting', { dataset: null }));
	assert.equal(orphan.title, 'Dataset deleted');
	assert.equal(orphan.subtitle, '');
	assert.equal(orphan.cover, null);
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

test('the home lists the merged checkpoint then the newest steps, five at most, with the rest counted', () => {
	assert.equal(HOME_CHECKPOINTS, 5);
	const listed = homeCheckpoints(RESULT);

	assert.deepEqual(listed.rows.map((row) => row.id), ['m', 'c6', 'c5', 'c4', 'c3']);
	assert.equal(listed.hidden, 2);
	assert.deepEqual(listed.rows[0], { id: 'm', title: 'Merged', detail: 'Mean of steps 400, 500, 600', score: 'no score', width: 0, best: false });
	assert.deepEqual(listed.rows[1], { id: 'c6', title: 'Step 600', detail: 'Highest score', score: '0.69', width: 69, best: true });
	assert.deepEqual(listed.rows[3], { id: 'c4', title: 'Step 400', detail: '', score: 'no score', width: 0, best: false });
	assert.deepEqual(homeCheckpoints({ checkpoints: [] }), { rows: [], hidden: 0 });
});

test('the preview shows the chosen checkpoint, else the highest score, else the newest step', () => {
	assert.deepEqual(previewRow(RESULT, 'c3'), { title: 'Step 300', cells: ['step-000300-0.png', null], merged: false });
	assert.deepEqual(previewRow(RESULT, null), { title: 'Step 600 (highest score)', cells: ['step-000600-0.png', 'step-000600-1.png'], merged: false });
	assert.deepEqual(previewRow(RESULT, 'm'), { title: 'Merged', cells: [null, null], merged: true });
	const unscored = { ...RESULT, checkpoints: RESULT.checkpoints.map((checkpoint) => ({ ...checkpoint, identity_score: null })) };
	assert.equal(previewRow(unscored, null).title, 'Step 600');
	assert.equal(previewRow({ checkpoints: [] }, null), null);
	assert.equal(previewRow(RESULT, 'c6').title, 'Step 600');
	const olderBest = { ...RESULT, checkpoints: RESULT.checkpoints.map((checkpoint) => (checkpoint.id === 'c3' ? { ...checkpoint, identity_score: 0.9 } : checkpoint)) };
	assert.equal(previewRow(olderBest, null).title, 'Step 300 (highest score)');
});

test('the show all button says how many more trainings it opens', () => {
	assert.equal(showAllLabel(2), 'Show all (2 more)');
	assert.equal(showAllLabel(1), 'Show all (1 more)');
});
