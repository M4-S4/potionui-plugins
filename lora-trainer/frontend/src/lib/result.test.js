import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	anotherExportNote,
	drawReady,
	mergeReady,
	renderFinished,
	renderState,
	LOAD_TEST_POLL_MS,
	exportName,
	exportNotes,
	exportHeading,
	exportReady,
	freedNote,
	loadTestState,
	purgeConfirm,
	purgeEstimate,
	likenessCurve,
	resultGrid,
	scoreNote
} from './result.js';

const PROMPTS = ['ann woman, smiling', 'ann woman, profile', 'ann woman, full body'];

const listed = (step, index) => ({ path: `samples/${String(step).padStart(6, '0')}-${index}.png`, prompt_index: index, seed: index + 1 });
const checkpoint = (id, step, fields) => ({ id, step, identity_score: null, samples: null, ...fields });
const answer = (checkpoints, fields) => ({ id: 'r1', state: 'selecting', chosen_checkpoint_id: null, config: { samples: { prompts: PROMPTS } }, checkpoints, load_test: null, ...fields });

test('the grid has one column per sample prompt of the run, in the order of the prompts', () => {
	assert.deepEqual(resultGrid(answer([])).prompts, PROMPTS);
	for (const config of [null, {}, { samples: {} }, { samples: { prompts: 'one' } }]) {
		assert.deepEqual(resultGrid(answer([], { config })).prompts, [], JSON.stringify(config));
	}
});

test('the grid has one row per checkpoint, newest first', () => {
	const grid = resultGrid(answer([checkpoint('c2', 200), checkpoint('c1', 100), checkpoint('c3', 300)]));

	assert.deepEqual(grid.rows.map((row) => [row.id, row.step]), [['c3', 300], ['c2', 200], ['c1', 100]]);
	const data = answer([checkpoint('c1', 100), checkpoint('c2', 200)]);
	resultGrid(data);
	assert.deepEqual(data.checkpoints.map((entry) => entry.id), ['c1', 'c2']);
	assert.deepEqual(resultGrid(answer(undefined)).rows, []);
});

test('each cell is the sample the server listed for that checkpoint and that prompt, by the last part of its path', () => {
	const samples = [listed(100, 2), listed(100, 0), { path: 'samples/deep/000100-1.png', prompt_index: 1 }];

	const [row] = resultGrid(answer([checkpoint('c1', 100, { samples })])).rows;

	assert.deepEqual(row.cells, ['000100-0.png', '000100-1.png', '000100-2.png']);
});

test('a checkpoint with no listed sample has only empty cells', () => {
	const grid = resultGrid(answer([checkpoint('c1', 100), checkpoint('c2', 200, { samples: [listed(200, 1)] })]));

	assert.deepEqual(grid.rows.map((row) => row.cells), [[null, '000200-1.png', null], [null, null, null]]);
});

test('a sample with no readable path, or for a prompt the run does not have, leaves its cell empty', () => {
	const samples = [{ path: 7, prompt_index: 0 }, { path: '', prompt_index: 1 }, listed(100, 3)];

	const [row] = resultGrid(answer([checkpoint('c1', 100, { samples })])).rows;

	assert.deepEqual(row.cells, [null, null, null]);
});

test('the identity score is shown with two decimals, and none when it was not computed', () => {
	const scores = [0.83493, -0.1, 0, null, '0.9', Number.NaN];
	const grid = resultGrid(answer(scores.map((score, index) => checkpoint(`c${index}`, 100 - index, { identity_score: score }))));

	assert.deepEqual(grid.rows.map((row) => row.score), ['0.83', '-0.10', '0.00', '', '', '']);
});

test('the checkpoints with the highest score are marked, and none when no score was computed', () => {
	const scored = (scores) => resultGrid(answer(scores.map((score, index) => checkpoint(`c${index}`, index, { identity_score: score })))).rows.map((row) => row.best);

	assert.deepEqual(scored([0.5, 0.71, 0.7]), [false, true, false]);
	assert.deepEqual(scored([0.2, 0.9]), [true, false]);
	assert.deepEqual(scored([-0.4, -0.2, null]), [false, true, false]);
	assert.deepEqual(scored([0.6, 0.6, 0.1]), [false, true, true]);
	assert.deepEqual(scored([null, '0.9']), [false, false]);
});

test('the checkpoint that was exported is marked as the chosen one', () => {
	const grid = resultGrid(answer([checkpoint('c1', 100), checkpoint('c2', 200)], { state: 'done', chosen_checkpoint_id: 'c1' }));

	assert.deepEqual(grid.rows.map((row) => [row.id, row.chosen]), [['c2', false], ['c1', true]]);
});

test('the name of the exported model is cleaned with the rules of the server', () => {
	const cleaned = (text) => exportName(text).name;

	assert.equal(cleaned('ann_v2'), 'ann_v2');
	assert.equal(cleaned('  Ann woman v2  '), 'Ann-woman-v2');
	assert.equal(cleaned('--ann--'), 'ann');
	assert.equal(cleaned('_ann_'), '_ann_');
	assert.equal(cleaned('Anné.v2!'), 'Ann--v2');
	assert.equal(cleaned('a😀b'), 'a-b');
	assert.equal(cleaned('a\tb\nc'), 'a-b-c');
});

test('a name that is empty or too long once cleaned is refused with the sentence of the server', () => {
	const refusal = 'Give the model a name of 1 to 64 letters, digits, dashes or underscores.';

	assert.equal(exportName('a').error, '');
	assert.equal(exportName('a'.repeat(64)).error, '');
	assert.equal(exportName(`  ${'a'.repeat(64)}!`).error, '');
	assert.equal(exportName('a'.repeat(65)).error, refusal);
	for (const text of ['', '   ', '---', 'éé', '😀']) assert.equal(exportName(text).error, refusal, text);
});

test('export is ready while the run waits for a choice or was exported, with a checkpoint chosen and a valid name', () => {
	for (const state of ['selecting', 'done']) {
		const run = { state };
		assert.equal(exportReady(run, 'c1', 'ann'), true, state);
		assert.equal(exportReady(run, null, 'ann'), false, state);
		assert.equal(exportReady(run, 'c1', '!!'), false, state);
	}
	for (const state of ['exporting', 'cancelled', 'failed']) assert.equal(exportReady({ state }, 'c1', 'ann'), false, state);
});

test('a checkpoint whose file the cleanup removed cannot be exported nor chosen in the grid', () => {
	const run = answer([checkpoint('c1', 100, { exportable: false }), checkpoint('c2', 200, { exportable: true }), checkpoint('c3', 300)], { state: 'done' });

	assert.equal(exportReady(run, 'c1', 'ann'), false);
	assert.equal(exportReady(run, 'c2', 'ann'), true);
	assert.equal(exportReady(run, 'c3', 'ann'), true);
	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.exportable]), [['c3', true], ['c2', true], ['c1', false]]);
});

test('after an export the export panel offers another checkpoint and the home card says where to export it', () => {
	const kept = answer([checkpoint('c1', 100, { exportable: true }), checkpoint('c2', 200, { exportable: true })], { state: 'done', chosen_checkpoint_id: 'c2' });
	const cleaned = answer([checkpoint('c1', 100, { exportable: false }), checkpoint('c2', 200, { exportable: true })], { state: 'done', chosen_checkpoint_id: 'c2' });
	const another = 'Another checkpoint, the merged one included, can still be exported from the full result.';

	assert.equal(exportHeading(answer([])), 'Export');
	assert.equal(exportHeading(kept), 'Export another checkpoint');
	assert.equal(anotherExportNote(kept), another);
	assert.equal(anotherExportNote(cleaned), '');
	assert.equal(anotherExportNote(answer([checkpoint('c1', 100, { exportable: true })])), '');
});

test('after the export the file is named, the library is told, and the base model is to be tagged by hand', () => {
	const inLibrary = 'The LoRA is now in the model library of the app, for the owner of this run.';
	const tagByHand = 'Tag its base model by hand in the model library, so the app stops warning that the LoRA has no base model.';

	assert.deepEqual(exportNotes({ file: 'ann-moss-v1.safetensors', base_model_tagged: false }), ['Saved as ann-moss-v1.safetensors.', inLibrary, tagByHand]);
	assert.deepEqual(exportNotes({ file: 'ann-moss-v1.safetensors', base_model_tagged: true }), ['Saved as ann-moss-v1.safetensors.', inLibrary]);
	assert.deepEqual(exportNotes({ file: 'ann-moss-v1.safetensors', base_model_tagged: 'true' }), ['Saved as ann-moss-v1.safetensors.', inLibrary, tagByHand]);
	assert.deepEqual(exportNotes({ file: 42, base_model_tagged: true }), [inLibrary]);
	assert.deepEqual(exportNotes(null), [inLibrary, tagByHand]);
});

test('identity scores that could not be computed are told plainly', () => {
	const missing = 'The server has no face models, so no identity score was computed.';

	assert.equal(scoreNote({ identity_available: true }), '');
	for (const available of [false, undefined, 'true', 1]) assert.equal(scoreNote({ identity_available: available }), missing, String(available));
});

test('a LoRA never tried offers a short test generation', () => {
	assert.deepEqual(loadTestState(null), { text: '', action: 'Test the LoRA with a short generation', live: false });
});

test('the test generation is told in plain words, followed while it waits or runs, and offered again once it failed', () => {
	const states = Object.fromEntries(
		['pending', 'running', 'completed', 'failed', 'cancelled', 'unknown'].map((status) => [status, loadTestState({ generation_id: 'g1', status })])
	);

	assert.deepEqual(states, {
		pending: { text: 'The test generation is waiting to start.', action: '', live: true },
		running: { text: 'The test generation is running.', action: '', live: true },
		completed: { text: 'The test generation finished.', action: '', live: false },
		failed: { text: 'The test generation failed.', action: 'Test again', live: false },
		cancelled: { text: 'The test generation was cancelled.', action: 'Test again', live: false },
		unknown: { text: 'The test generation can no longer be found.', action: 'Test again', live: false }
	});
	assert.deepEqual(loadTestState({ generation_id: 'g1', status: 'paused' }), { text: 'paused', action: '', live: false });
});

test('the result is read again every three seconds while the test generation is followed', () => {
	assert.equal(LOAD_TEST_POLL_MS, 3000);
});

test('the space a clean up frees is told in a readable size, and nothing is offered when nothing is left', () => {
	assert.deepEqual(purgeEstimate({ bytes: 1024 ** 3 * 2.5 }), { size: '2.5 GB', text: 'Cleaning up frees 2.5 GB.', ready: true });
	assert.deepEqual(purgeEstimate({ bytes: 1 }), { size: '1 B', text: 'Cleaning up frees 1 B.', ready: true });
	assert.deepEqual(purgeEstimate({ bytes: 0 }), { size: '0 B', text: 'Nothing is left to clean up.', ready: false });
	for (const bytes of ['1024', null, -1]) {
		assert.deepEqual(purgeEstimate({ bytes }), { size: '', text: 'Nothing is left to clean up.', ready: false }, String(bytes));
	}
});

test('the clean up asks first, with the size and what goes and what stays', () => {
	const done = purgeConfirm({ state: 'done', chosen_checkpoint_id: 'c1' }, '2.5 GB');
	const failed = purgeConfirm({ state: 'failed', chosen_checkpoint_id: null }, '1.0 GB');

	assert.deepEqual(done, {
		title: 'Clean up run',
		message:
			'Free 2.5 GB? Goes: the checkpoints that were not chosen, the optimizer states and the caches. Stays: the chosen LoRA, the samples and the journal.',
		variant: 'danger',
		confirmLabel: 'Clean up'
	});
	assert.equal(failed.message, 'Free 1.0 GB? Goes: the checkpoints, the optimizer states and the caches. Stays: the samples and the journal.');
	assert.equal(purgeConfirm({ chosen_checkpoint_id: '' }, '1 B').message, 'Free 1 B? Goes: the checkpoints, the optimizer states and the caches. Stays: the samples and the journal.');
});

test('the space freed by the clean up is told in a readable size', () => {
	assert.equal(freedNote({ bytes: 1536 }), 'Freed 1.5 KB.');
	assert.equal(freedNote({ bytes: 0 }), 'Freed 0 B.');
});

test('a merged checkpoint comes first and names the steps it is the mean of', () => {
	const merged = checkpoint('m', 300, { merged_steps: [100, 200, 300], samples: [] });
	const grid = resultGrid(answer([checkpoint('c1', 100), checkpoint('c3', 300), merged, checkpoint('c2', 200)]));

	assert.deepEqual(grid.rows.map((row) => [row.id, row.merged]), [
		['m', 'Mean of steps 100, 200, 300'],
		['c3', ''],
		['c2', ''],
		['c1', '']
	]);
	assert.deepEqual(grid.rows[0].cells, [null, null, null]);
	assert.equal(resultGrid(answer([checkpoint('m', 300, { merged_steps: [] })])).rows[0].merged, 'Mean of the last checkpoints');
});

test('the likeness curve places each scored checkpoint by step and by score, the best one marked', () => {
	const data = answer([
		checkpoint('c3', 300, { identity_score: 0.5 }),
		checkpoint('c1', 100, { identity_score: 0.1 }),
		checkpoint('c2', 200, { identity_score: 0.3 }),
		checkpoint('m', 300, { identity_score: 0.9, merged_steps: [200, 300] }),
		checkpoint('c4', 400)
	]);

	const curve = likenessCurve(data, 100, 40);

	assert.deepEqual(curve.points, [
		{ step: 100, score: '0.10', x: 0, y: 40, best: false },
		{ step: 200, score: '0.30', x: 50, y: 20, best: false },
		{ step: 300, score: '0.50', x: 100, y: 0, best: true }
	]);
	assert.equal(curve.path, 'M0,40L50,20L100,0');
	assert.deepEqual(curve.best, { step: 300, score: '0.50' });
});

test('the likeness curve is flat for equal scores, centred for one, and empty without scores', () => {
	const flat = likenessCurve(answer([checkpoint('c1', 100, { identity_score: 0.4 }), checkpoint('c2', 300, { identity_score: 0.4 })]), 100, 40);
	assert.deepEqual(flat.points.map((point) => [point.x, point.y, point.best]), [[0, 20, true], [100, 20, true]]);
	assert.deepEqual(flat.best, { step: 300, score: '0.40' });

	const single = likenessCurve(answer([checkpoint('c1', 100, { identity_score: 0.4 })]), 100, 40);
	assert.deepEqual(single.points.map((point) => [point.x, point.y]), [[50, 20]]);

	for (const scores of [[], [null, '0.9', Number.NaN]]) {
		const empty = likenessCurve(answer(scores.map((score, index) => checkpoint(`c${index}`, index, { identity_score: score }))), 100, 40);
		assert.deepEqual(empty, { points: [], path: '', best: null });
	}
});

const merged = (id, steps, fields) => checkpoint(id, steps.at(-1), { merged_steps: steps, ...fields });
const drawing = (fields) => ({ checkpoint_id: 'm1', status: 'running', done: 0, total: null, message: '', ...fields });

test('only steps still on disk can be ticked for a merge, never a merged checkpoint', () => {
	const run = answer([checkpoint('c1', 100, { exportable: false }), checkpoint('c2', 200), merged('m1', [100, 200])]);

	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.mergeable]), [['m1', false], ['c2', true], ['c1', false]]);
});

test('a merge needs two ticked steps of a finished run and no drawing in progress', () => {
	const steps = [checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false }), merged('m1', [100, 200])];
	for (const state of ['selecting', 'done']) {
		const run = answer(steps, { state });
		assert.equal(mergeReady(run, ['c1', 'c2']), true, state);
		assert.equal(mergeReady(run, ['c1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'c1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'c3']), false, state);
		assert.equal(mergeReady(run, ['c1', 'm1']), false, state);
		assert.equal(mergeReady(run, ['c1', 'gone']), false, state);
		assert.equal(mergeReady({ ...run, render: drawing() }, ['c1', 'c2']), false, state);
	}
	for (const state of ['exporting', 'cancelled']) assert.equal(mergeReady(answer(steps, { state }), ['c1', 'c2']), false, state);
});

test('samples can be drawn for a checkpoint still on disk that has none, one drawing at a time', () => {
	const run = answer([checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200, { exportable: false }), merged('m1', [100, 200], { samples: [] })]);

	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.drawable]), [['m1', true], ['c2', false], ['c1', false]]);
	assert.equal(drawReady(run, 'm1'), true);
	assert.equal(drawReady(run, 'c2'), false);
	assert.equal(drawReady(run, 'unknown'), false);
	assert.equal(drawReady({ ...run, render: drawing() }, 'm1'), false);
	assert.equal(drawReady({ ...run, render: drawing({ status: 'failed' }) }, 'm1'), true);
	assert.equal(drawReady({ ...run, state: 'exporting' }, 'm1'), false);
});

test('a drawing in progress is followed with its count, and an ended one says only why it failed', () => {
	assert.deepEqual(renderState(null), { live: false, text: '', failed: false });
	assert.deepEqual(renderState(drawing()), { live: true, text: 'Drawing the samples…', failed: false });
	assert.deepEqual(renderState(drawing({ done: 1, total: 2 })), { live: true, text: 'Drawing the samples 1 / 2…', failed: false });
	assert.deepEqual(renderState(drawing({ status: 'done', done: 2, total: 2 })), { live: false, text: '', failed: false });
	assert.deepEqual(renderState(drawing({ status: 'stopped', message: 'A generation needed the card.' })), { live: false, text: 'A generation needed the card.', failed: true });
	assert.deepEqual(renderState(drawing({ status: 'failed' })), { live: false, text: 'The samples could not be drawn.', failed: true });
});

test('the scores are computed again only when the drawing followed on the page has just finished', () => {
	assert.equal(renderFinished(drawing(), drawing({ status: 'done' })), true);
	assert.equal(renderFinished(drawing({ status: 'done' }), drawing({ status: 'done' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'failed' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'done', checkpoint_id: 'c1' })), false);
	assert.equal(renderFinished(null, drawing({ status: 'done' })), false);
});
