import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
	anotherExportNote,
	checkpointRows,
	mergeShown,
	pickedCheckpoint,
	pickerOptions,
	testAction,
	testImage,
	testView,
	exportTitle,
	mergeLabel,
	nameHint,
	scoreBar,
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
	scoreBars,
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
	assert.equal(scoreNote({ identity_available: false, likeness: 'face' }), missing);
	assert.equal(scoreNote({ identity_available: false, likeness: 'image' }), 'The server has no image embedder, so no likeness score was computed.');
	assert.equal(scoreNote({ identity_available: true, likeness: 'image' }), '');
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
		completed: { text: 'The test generation finished.', action: 'Test again', live: false },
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

test('score bars run from the first step to the last, merged at the end, each with its score and margin box', () => {
	const data = answer([
		checkpoint('c3', 300, { identity_score: 0.6, identity_margin: 0.1 }),
		checkpoint('c1', 100, { identity_score: 0.2, identity_margin: 0.1 }),
		checkpoint('m', 300, { identity_score: 0.5, merged_steps: [200, 300] }),
		checkpoint('c2', 200)
	]);

	const bars = scoreBars(data, 40);

	assert.deepEqual(bars.map((bar) => [bar.id, bar.label, bar.merged]), [['c1', '100', false], ['c2', '200', false], ['c3', '300', false], ['m', 'M', true]]);
	assert.deepEqual(bars.map((bar) => bar.fill), [11, 0, 34, 29]);
	assert.deepEqual(bars[0].band, { bottom: 6, height: 11 });
	assert.deepEqual(bars[2].band, { bottom: 29, height: 11 });
	assert.equal(bars[1].band, null);
	assert.equal(bars[3].band, null);
	assert.deepEqual(bars.map((bar) => bar.best), [false, false, true, false]);
	assert.deepEqual(bars.map((bar) => bar.title), ['Step 100 · 0.20 ± 0.10', 'Step 200 · no score', 'Step 300 · 0.60 ± 0.10', 'Merged · 0.50']);
});

test('score bars keep equal scores level, start low for one score, and are empty without scores', () => {
	const close = scoreBars(answer([checkpoint('c1', 100, { identity_score: 0.6, identity_margin: 0.02 }), checkpoint('c2', 200, { identity_score: 0.7, identity_margin: 0.02 })]), 40);
	assert.deepEqual(close.map((bar) => bar.fill), [13, 35]);

	const equal = scoreBars(answer([checkpoint('c1', 100, { identity_score: 0.4 }), checkpoint('c2', 200, { identity_score: 0.4 })]), 40);
	assert.deepEqual(equal.map((bar) => bar.fill), [40, 40]);

	const single = scoreBars(answer([checkpoint('c1', 100, { identity_score: 0.4, identity_margin: 0.1 })]), 40);
	assert.ok(single[0].fill > 0 && single[0].fill < 40);
	assert.equal(single[0].band.bottom + single[0].band.height, 40);

	for (const scores of [[], [null, '0.9', Number.NaN]]) {
		assert.deepEqual(scoreBars(answer(scores.map((score, index) => checkpoint(`c${index}`, index + 1, { identity_score: score }))), 40), []);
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

test('a drawing in progress is followed with the image being drawn, and an ended one says only why it failed', () => {
	const idle = { live: false, text: '', failed: false, refine: false, progress: null };
	assert.deepEqual(renderState(null), idle);
	assert.deepEqual(renderState(drawing()), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ done: 0, total: 2 })), { live: true, text: 'Drawing the samples · image 1 of 2', failed: false, refine: false, progress: 0 });
	assert.deepEqual(renderState(drawing({ done: 1, total: 2 })), { live: true, text: 'Drawing the samples · image 2 of 2', failed: false, refine: false, progress: 50 });
	assert.deepEqual(renderState(drawing({ done: 2, total: 2 })), { live: true, text: 'Drawing the samples · image 2 of 2', failed: false, refine: false, progress: 100 });
	assert.deepEqual(renderState(drawing({ done: null, total: 2 })), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ done: 1, total: 0 })), { live: true, text: 'Drawing the samples…', failed: false, refine: false, progress: null });
	assert.deepEqual(renderState(drawing({ status: 'done', done: 2, total: 2 })), { ...idle });
	assert.deepEqual(renderState(drawing({ status: 'stopped', message: 'A generation needed the card.' })), { ...idle, text: 'A generation needed the card.', failed: true });
	assert.deepEqual(renderState(drawing({ status: 'failed' })), { ...idle, text: 'The samples could not be drawn.', failed: true });
});

test('a refinement of the score is told as such while it runs and when it fails', () => {
	assert.deepEqual(renderState(drawing({ refine: true, done: 2, total: 8 })), { live: true, text: 'Refining the score · image 3 of 8', failed: false, refine: true, progress: 25 });
	assert.deepEqual(renderState(drawing({ refine: true })), { live: true, text: 'Refining the score…', failed: false, refine: true, progress: null });
	assert.deepEqual(renderState(drawing({ refine: true, status: 'failed' })), { live: false, text: 'The score could not be refined.', failed: true, refine: true, progress: null });
	assert.deepEqual(renderState(drawing({ refine: true, status: 'done' })), { live: false, text: '', failed: false, refine: true, progress: null });
	assert.equal(renderState(drawing({ refine: 'true', done: 0, total: 2 })).text, 'Drawing the samples · image 1 of 2');
});

test('the scores are computed again only when the drawing followed on the page has just finished', () => {
	assert.equal(renderFinished(drawing(), drawing({ status: 'done' })), true);
	assert.equal(renderFinished(drawing({ status: 'done' }), drawing({ status: 'done' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'failed' })), false);
	assert.equal(renderFinished(drawing(), drawing({ status: 'done', checkpoint_id: 'c1' })), false);
	assert.equal(renderFinished(null, drawing({ status: 'done' })), false);
});

const scored = (path, prompt_index, score) => ({ path, prompt_index, seed: 1, score });

test('the score bar fills up to the score on a scale of 0 to 1, with its margin as a band around it', () => {
	assert.deepEqual(scoreBar(0.6, 0.05), { fill: 60, band: { left: 55, width: 10 } });
	assert.deepEqual(scoreBar(0.625, 0.031), { fill: 62.5, band: { left: 59.4, width: 6.2 } });
	assert.deepEqual(scoreBar(0.4, null), { fill: 40, band: null });
	assert.deepEqual(scoreBar(0.4, 0), { fill: 40, band: null });
	assert.deepEqual(scoreBar(0.4, -0.1), { fill: 40, band: null });
	assert.deepEqual(scoreBar(0.4, '0.1'), { fill: 40, band: null });
	for (const score of [null, '0.5', Number.NaN]) assert.equal(scoreBar(score, 0.1), null, String(score));
});

test('the score bar and its band stay inside the scale', () => {
	assert.deepEqual(scoreBar(0.97, 0.05), { fill: 97, band: { left: 92, width: 8 } });
	assert.deepEqual(scoreBar(0.02, 0.05), { fill: 2, band: { left: 0, width: 7 } });
	assert.deepEqual(scoreBar(-0.2, 0.05), { fill: 0, band: { left: 0, width: 0 } });
	assert.deepEqual(scoreBar(1.4, 0.05), { fill: 100, band: { left: 100, width: 0 } });
});

test('each row of the list names its checkpoint, its score with its margin, and its bar', () => {
	const run = answer([
		checkpoint('c1', 100, { identity_score: 0.6, identity_margin: 0.05 }),
		checkpoint('c2', 200, { identity_score: 0.4, identity_margin: null }),
		merged('m1', [100, 200], { identity_score: 0.5, identity_margin: 0.034 }),
		checkpoint('c3', 300)
	]);

	assert.deepEqual(
		resultGrid(run).rows.map((row) => [row.id, row.label, row.score, row.margin, row.bar]),
		[
			['m1', 'Merged', '0.50', '± 0.03', { fill: 50, band: { left: 46.6, width: 6.8 } }],
			['c3', 'Step 300', '', '', null],
			['c2', 'Step 200', '0.40', '', { fill: 40, band: null }],
			['c1', 'Step 100', '0.60', '± 0.05', { fill: 60, band: { left: 55, width: 10 } }]
		]
	);
	assert.equal(resultGrid(answer([checkpoint('c1', 100, { identity_margin: 0.05 })])).rows[0].margin, '');
	assert.equal(resultGrid(answer([checkpoint('c1', 100, { identity_score: 0.5, identity_margin: 0 })])).rows[0].margin, '');
	assert.equal(resultGrid(answer([checkpoint('c1', 100, { identity_score: 0.5, identity_margin: 0.1 })])).rows[0].margin, '± 0.10');
});

test('the detail line of a row tells what the checkpoint is and how many images it has', () => {
	const run = answer(
		[
			checkpoint('c1', 100, { identity_score: 0.6, samples: [listed(100, 0), listed(100, 1), listed(100, 0)] }),
			checkpoint('c2', 200, { identity_score: 0.4, samples: [listed(200, 0)] }),
			checkpoint('c3', 300, { exportable: false }),
			merged('m1', [100, 200], { samples: [] })
		],
		{ state: 'done', chosen_checkpoint_id: 'c2' }
	);

	assert.deepEqual(
		resultGrid(run).rows.map((row) => [row.id, row.images, row.detail]),
		[
			['m1', 0, [{ text: 'Mean of steps 100, 200', tone: 'muted' }, { text: 'No samples', tone: 'muted' }]],
			['c3', 0, [{ text: 'Removed by the cleanup', tone: 'subtle' }, { text: 'No samples', tone: 'muted' }]],
			['c2', 1, [{ text: 'Exported', tone: 'accent' }, { text: '1 image', tone: 'muted' }]],
			['c1', 3, [{ text: 'Highest score', tone: 'success' }, { text: '3 images', tone: 'muted' }]]
		]
	);
});

test('the row of the checkpoint being drawn says so, only while the drawing runs', () => {
	const steps = [checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200)];
	const details = (render) => resultGrid(answer(steps, { render })).rows.map((row) => row.detail.map((badge) => badge.text));

	assert.deepEqual(details(drawing({ checkpoint_id: 'c2' })), [['Drawing the samples', 'No samples'], ['1 image']]);
	assert.deepEqual(details(drawing({ checkpoint_id: 'c1', refine: true })), [['No samples'], ['Refining the score', '1 image']]);
	assert.deepEqual(details(drawing({ checkpoint_id: 'c1', refine: true, status: 'done' })), [['No samples'], ['1 image']]);
	assert.deepEqual(details(drawing({ checkpoint_id: 'c1', refine: 'true' })), [['No samples'], ['Drawing the samples', '1 image']]);
	assert.deepEqual(details(null), [['No samples'], ['1 image']]);
});

test('every listed sample of a checkpoint is shown, refined ones included, with its prompt and its score', () => {
	const samples = [
		scored('samples/000100-0.png', 0, 0.71234),
		scored('samples/000100-1.png', 1, null),
		scored('samples/000100-0-r1.png', 0, 0.5),
		scored('', 1, 0.3),
		null,
		{ path: 'samples/odd.png', prompt_index: '1', score: '0.4' }
	];

	const [row] = resultGrid(answer([checkpoint('c1', 100, { samples })])).rows;

	assert.deepEqual(row.samples, [
		{ name: '000100-0.png', caption: 'Prompt 1 · 0.71' },
		{ name: '000100-1.png', caption: 'Prompt 2' },
		{ name: '000100-0-r1.png', caption: 'Prompt 1 · 0.50' },
		{ name: 'odd.png', caption: '' }
	]);
	assert.equal(row.images, 6);
	assert.deepEqual(row.cells, ['000100-0.png', '000100-1.png', null]);
});

test('a checkpoint still on disk with samples can have its score refined, one without can have them drawn', () => {
	const run = answer([checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false, samples: [listed(300, 0)] })]);

	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.drawable, row.refinable]), [['c3', false, false], ['c2', true, false], ['c1', false, true]]);
});

test('the picked checkpoint is the one clicked, else the exported one, else the highest score, else the newest step', () => {
	const steps = [
		checkpoint('c1', 100, { identity_score: 0.7, samples: [scored('samples/a.png', 0, 0.7)] }),
		checkpoint('c2', 200, { identity_score: 0.3 }),
		merged('m1', [100, 200])
	];
	const run = answer(steps);

	assert.equal(pickedCheckpoint(run, null), 'c1');
	assert.equal(pickedCheckpoint(run, 'gone'), 'c1');
	assert.equal(pickedCheckpoint(run, 'c2'), 'c2');
	assert.equal(pickedCheckpoint(run, 'm1'), 'm1');
	assert.equal(pickedCheckpoint(answer(steps, { state: 'done', chosen_checkpoint_id: 'c2' }), null), 'c2');
	assert.equal(pickedCheckpoint(answer(steps, { state: 'done', chosen_checkpoint_id: 'c2' }), 'm1'), 'm1');
	const unscored = answer([checkpoint('c1', 100), checkpoint('c2', 200), merged('m1', [100, 200])]);
	assert.equal(pickedCheckpoint(unscored, null), 'c2');
	assert.equal(pickedCheckpoint(answer([merged('m1', [100, 200])]), null), 'm1');
	assert.equal(pickedCheckpoint(answer([]), null), null);
});

test('the checkpoint picker lists every row in the order of the list, with its score and what it is', () => {
	const steps = [
		checkpoint('c1', 100, { identity_score: 0.7 }),
		checkpoint('c2', 200, { identity_score: 0.3, exportable: false }),
		merged('m1', [100, 200])
	];

	assert.deepEqual(pickerOptions(answer(steps, { state: 'done', chosen_checkpoint_id: 'c1' })), [
		{ id: 'm1', text: 'Merged · no score' },
		{ id: 'c2', text: 'Step 200 · 0.30 · Removed by the cleanup' },
		{ id: 'c1', text: 'Step 100 · 0.70 · Highest score · Exported' }
	]);
	assert.deepEqual(pickerOptions(answer([])), []);
});

test('every row of the list gives all the images of its checkpoint', () => {
	const samples = [scored('samples/a.png', 0, 0.7), scored('samples/b.png', 1, 0.6), scored('samples/c.png', 0, 0.5)];
	const rows = checkpointRows(answer([checkpoint('c1', 100, { samples }), checkpoint('c2', 200)]));

	assert.deepEqual(rows.map((row) => [row.id, row.samples.map((cell) => cell.name)]), [['c2', []], ['c1', ['a.png', 'b.png', 'c.png']]]);
	assert.equal(rows[1].empty, '');
});

test('a row without images asks to draw them when it can, and says there are none otherwise', () => {
	const steps = [checkpoint('c1', 100), checkpoint('c2', 200, { exportable: false }), checkpoint('c3', 300, { samples: [{ path: '', prompt_index: 0 }] })];
	const empty = (fields, id) => checkpointRows(answer(steps, fields)).find((row) => row.id === id).empty;
	const drawThem = 'No samples yet. Draw them to see this checkpoint and give it a score.';
	const none = 'No samples for this checkpoint.';

	assert.equal(empty({}, 'c1'), drawThem);
	assert.equal(empty({ state: 'done' }, 'c1'), drawThem);
	assert.equal(empty({ state: 'exporting' }, 'c1'), none);
	assert.equal(empty({}, 'c2'), none);
	assert.equal(empty({}, 'c3'), none);
});

test('a row offers to draw samples without images, to refine the score with images, while the run can be exported', () => {
	const steps = [checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false })];
	const offers = (fields, id) => {
		const row = checkpointRows(answer(steps, fields)).find((entry) => entry.id === id);
		return [row.draw, row.refine, row.ready];
	};

	assert.deepEqual(offers({}, 'c1'), [false, true, true]);
	assert.deepEqual(offers({}, 'c2'), [true, false, true]);
	assert.deepEqual(offers({}, 'c3'), [false, false, false]);
	assert.deepEqual(offers({ state: 'done' }, 'c1'), [false, true, true]);
	assert.deepEqual(offers({ state: 'exporting' }, 'c1'), [false, false, false]);
	assert.deepEqual(offers({ state: 'cancelled' }, 'c2'), [false, false, false]);
	assert.deepEqual(offers({ render: drawing({ checkpoint_id: 'c2' }) }, 'c1'), [false, true, false]);
	assert.deepEqual(offers({ render: drawing({ checkpoint_id: 'c2', status: 'failed' }) }, 'c1'), [false, true, true]);
});

test('each row follows only the drawing of its own checkpoint', () => {
	const steps = [checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200)];
	const render = drawing({ checkpoint_id: 'c1', refine: true, done: 4, total: 8 });
	const rendered = (fields) => Object.fromEntries(checkpointRows(answer(steps, fields)).map((row) => [row.id, row.render]));

	assert.deepEqual(rendered({ render }).c1, { live: true, text: 'Refining the score · image 5 of 8', failed: false, refine: true, progress: 50 });
	assert.deepEqual(rendered({ render }).c2, { live: false, text: '', failed: false, refine: false, progress: null });
	assert.equal(rendered({ render: { ...render, status: 'failed', message: 'Stopped.' } }).c1.text, 'Stopped.');
});

const exportedRun = (fields) =>
	answer([checkpoint('c1', 100), checkpoint('c2', 200, { exportable: false }), merged('m1', [100, 200])], {
		state: 'done',
		chosen_checkpoint_id: 'c1',
		output_model_id: 'model-1',
		...fields
	});

test('the exported checkpoint is tested as it is, without a name', () => {
	assert.deepEqual(testAction(exportedRun(), 'c1', ''), { label: 'Test', exportFirst: false, ready: true });
	assert.deepEqual(testAction(exportedRun({ chosen_checkpoint_id: 'm1' }), 'm1', ''), { label: 'Test', exportFirst: false, ready: true });
	for (const status of ['completed', 'failed', 'cancelled', 'unknown']) {
		assert.equal(testAction(exportedRun({ load_test: { generation_id: 'g1', status } }), 'c1', '').ready, true, status);
	}
});

test('another checkpoint is exported first under a valid name, then tested', () => {
	assert.deepEqual(testAction(exportedRun(), 'm1', 'ann'), { label: 'Export and test', exportFirst: true, ready: true });
	assert.deepEqual(testAction(exportedRun(), 'm1', ''), { label: 'Export and test', exportFirst: true, ready: false });
	assert.equal(testAction(exportedRun(), 'm1', '!!').ready, false);
	assert.equal(testAction(exportedRun(), 'c2', 'ann').ready, false);
	assert.deepEqual(testAction(answer([checkpoint('c1', 100)]), 'c1', 'ann'), { label: 'Export and test', exportFirst: true, ready: true });
	assert.equal(testAction(exportedRun({ output_model_id: null }), 'c1', 'ann').exportFirst, true);
});

test('no test can start while one is followed, nor for a run that cannot be exported or a checkpoint that is not listed', () => {
	for (const status of ['pending', 'running']) {
		const run = exportedRun({ load_test: { generation_id: 'g1', status } });
		assert.equal(testAction(run, 'c1', '').ready, false, status);
		assert.equal(testAction(run, 'm1', 'ann').ready, false, status);
	}
	for (const state of ['exporting', 'cancelled', 'failed']) {
		assert.equal(testAction(exportedRun({ state }), 'c1', 'ann').ready, false, state);
		assert.equal(testAction(exportedRun({ state }), 'm1', 'ann').ready, false, state);
	}
	assert.deepEqual(testAction(exportedRun(), 'gone', 'ann'), { label: 'Test', exportFirst: false, ready: false });
});

test('the last test names the exported checkpoint, tells its status and asks for its image only once completed', () => {
	assert.equal(testView(exportedRun()), null);
	assert.deepEqual(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'completed' } })), {
		title: 'Test · Step 100',
		text: 'The test generation finished.',
		generationId: 'g1',
		completed: true
	});
	assert.deepEqual(testView(exportedRun({ chosen_checkpoint_id: 'm1', load_test: { generation_id: 'g2', status: 'running' } })), {
		title: 'Test · Merged',
		text: 'The test generation is running.',
		generationId: 'g2',
		completed: false
	});
	assert.equal(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'pending' } })).completed, false);
	assert.equal(testView(exportedRun({ load_test: { generation_id: 'g1', status: 'failed' } })).text, 'The test generation failed.');
	assert.equal(testView(exportedRun({ chosen_checkpoint_id: 'gone', load_test: { generation_id: 'g1', status: 'failed' } })).title, 'Test');
});

test('the test image is the first image file of the generation, medium on the page and full size when opened', () => {
	const files = [
		{ id: 'v1', file_type: 'VIDEO', mime_type: 'video/mp4' },
		{ id: 'f/2', file_type: 'IMAGE', mime_type: 'image/png' },
		{ id: 'f3', file_type: 'IMAGE', mime_type: 'image/png' }
	];

	assert.deepEqual(testImage({ files }), { src: '/api/media/files/f%2F2?size=medium', href: '/api/media/files/f%2F2' });
	assert.deepEqual(testImage({ files: [{ id: 7, file_type: null, mime_type: 'image/webp' }] }), { src: '/api/media/files/7?size=medium', href: '/api/media/files/7' });
	assert.deepEqual(testImage({ files: [{ id: 'a', file_type: 'image' }] }).href, '/api/media/files/a');
});

test('a generation without an image file gives no test image', () => {
	for (const generation of [null, {}, { files: null }, { files: [] }, { files: [{ id: 'v1', file_type: 'VIDEO', mime_type: 'video/mp4' }] }, { files: [{ file_type: 'IMAGE' }] }, { files: [{ id: '', mime_type: 'image/png' }] }]) {
		assert.equal(testImage(generation), null, JSON.stringify(generation));
	}
});

test('the merge button shows once two steps that can be merged are ticked', () => {
	const run = answer([checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300, { exportable: false }), merged('m1', [100, 200])]);

	assert.equal(mergeShown(run, []), false);
	assert.equal(mergeShown(run, ['c1']), false);
	assert.equal(mergeShown(run, ['c1', 'c1']), false);
	assert.equal(mergeShown(run, ['c1', 'c3', 'm1']), false);
	assert.equal(mergeShown(run, ['c1', 'c2']), true);
	assert.equal(mergeShown({ ...run, render: drawing() }, ['c1', 'c2']), true);
	assert.equal(mergeShown(run, null), false);
});

test('the export section names the picked checkpoint, and keeps its heading while none is picked', () => {
	const steps = [checkpoint('c1', 100), merged('m1', [100, 200])];

	assert.equal(exportTitle(answer(steps), 'c1'), 'Export step 100');
	assert.equal(exportTitle(answer(steps), 'm1'), 'Export the merged checkpoint');
	assert.equal(exportTitle(answer(steps), null), 'Export');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), null), 'Export another checkpoint');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), 'gone'), 'Export another checkpoint');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), 'c1'), 'Export step 100');
});

test('the merge button counts the steps that will be merged once two or more are ticked', () => {
	const run = answer([checkpoint('c1', 100), checkpoint('c2', 200), checkpoint('c3', 300), checkpoint('c4', 400, { exportable: false }), merged('m1', [100, 200])]);

	assert.equal(mergeLabel(run, []), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c4', 'm1']), 'Merge steps');
	assert.equal(mergeLabel(run, ['c1', 'c2']), 'Merge 2 steps');
	assert.equal(mergeLabel(run, ['c1', 'c2', 'c3', 'c4']), 'Merge 3 steps');
	assert.equal(mergeLabel(run, null), 'Merge steps');
});

test('under the name field the start of the file name is told, or why the name is refused once something is typed', () => {
	assert.deepEqual(nameHint(''), { text: 'The file name starts with the name you type.', error: false });
	assert.deepEqual(nameHint('Ann v2'), { text: 'The file name starts with Ann-v2.', error: false });
	assert.deepEqual(nameHint('!!'), { text: 'Give the model a name of 1 to 64 letters, digits, dashes or underscores.', error: true });
	assert.deepEqual(nameHint(' '), { text: 'Give the model a name of 1 to 64 letters, digits, dashes or underscores.', error: true });
});
