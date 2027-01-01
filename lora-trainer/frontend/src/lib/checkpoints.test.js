import { test } from 'node:test';
import assert from 'node:assert/strict';
import { checkpointRows, peopleNote, pickedCheckpoint, pickerOptions, resultGrid, scoreBar, scoreBars, scoreMeaning, scoreNote } from './checkpoints.js';
import { answer, checkpoint, drawing, listed, merged } from './testSupport.js';

const scored = (path, prompt_index, score) => ({ path, prompt_index, seed: 1, score });

test('the grid has one row per checkpoint, newest first', () => {
	const grid = resultGrid(answer([checkpoint('c2', 200), checkpoint('c1', 100), checkpoint('c3', 300)]));

	assert.deepEqual(grid.rows.map((row) => [row.id, row.step]), [['c3', 300], ['c2', 200], ['c1', 100]]);
	const data = answer([checkpoint('c1', 100), checkpoint('c2', 200)]);
	resultGrid(data);
	assert.deepEqual(data.checkpoints.map((entry) => entry.id), ['c1', 'c2']);
	assert.deepEqual(resultGrid(answer(undefined)).rows, []);
});

test('a checkpoint with no listed sample shows none', () => {
	const grid = resultGrid(answer([checkpoint('c1', 100), checkpoint('c2', 200, { samples: [listed(200, 1)] })]));

	assert.deepEqual(grid.rows.map((row) => row.samples.map(({ name }) => name)), [['000200-1.png'], []]);
});

test('samples drawn several times for one prompt carry the place of that prompt', () => {
	const run = answer([checkpoint('c1', 100, { samples: [0, 1, 2, 3].map((index) => listed(100, index)) })], { config: { samples: { prompts: ['a', 'a', 'b', 'b'] } } });

	assert.deepEqual(resultGrid(run).rows[0].samples.map(({ caption }) => caption), ['Prompt 1', 'Prompt 1', 'Prompt 2', 'Prompt 2']);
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

test('identity scores that could not be computed are told plainly', () => {
	const missing = 'The server has no face models, so no identity score was computed.';

	assert.equal(scoreNote({ identity_available: true }), '');
	for (const available of [false, undefined, 'true', 1]) assert.equal(scoreNote({ identity_available: available }), missing, String(available));
	assert.equal(scoreNote({ identity_available: false, likeness: 'face' }), missing);
	assert.equal(scoreNote({ identity_available: false, likeness: 'image' }), 'The server has no image embedder, so no likeness score was computed.');
	assert.equal(scoreNote({ identity_available: true, likeness: 'image' }), '');
	assert.equal(scoreNote({ identity_available: true, likeness: 'cutout', whole_images: false }), '');
	assert.match(scoreNote({ identity_available: true, likeness: 'image', whole_images: true }), /compares whole images/);
	assert.match(scoreNote({ identity_available: false, likeness: 'cutout' }), /background removal model/);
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

test('only steps still on disk can be ticked for a merge, never a merged checkpoint', () => {
	const run = answer([checkpoint('c1', 100, { exportable: false }), checkpoint('c2', 200), merged('m1', [100, 200])]);

	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.mergeable]), [['m1', false], ['c2', true], ['c1', false]]);
});

test('samples can be drawn for a checkpoint still on disk that has none, one drawing at a time', () => {
	const run = answer([checkpoint('c1', 100, { samples: [listed(100, 0)] }), checkpoint('c2', 200, { exportable: false }), merged('m1', [100, 200], { samples: [] })]);

	assert.deepEqual(resultGrid(run).rows.map((row) => [row.id, row.drawable]), [['m1', true], ['c2', false], ['c1', false]]);
	const readyWith = (changes) => checkpointRows({ ...run, ...changes }).filter((row) => row.ready).map((row) => row.id);
	assert.deepEqual(readyWith({}), ['m1', 'c1']);
	assert.deepEqual(readyWith({ render: drawing() }), []);
	assert.deepEqual(readyWith({ render: drawing({ status: 'failed' }) }), ['m1', 'c1']);
	assert.deepEqual(readyWith({ state: 'exporting' }), []);
});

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
			['c3', 0, [{ text: 'Deleted', tone: 'subtle' }, { text: 'No samples', tone: 'muted' }]],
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
	const gone = { exportable: false };
	assert.equal(pickedCheckpoint(answer([checkpoint('c1', 100, { identity_score: 0.5 }), checkpoint('c2', 200, { identity_score: 0.9, ...gone })], { state: 'done', chosen_checkpoint_id: 'c2' }), null), 'c1');
	assert.equal(pickedCheckpoint(answer([checkpoint('c1', 100, gone), checkpoint('c2', 200, gone)]), null), 'c2');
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
		{ id: 'c2', text: 'Step 200 · 0.30 · Deleted' },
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

test('a score given by a language model is explained as an estimate, and a missing one says why', () => {
	assert.match(scoreMeaning({ likeness: 'judge' }), /share of the samples .* estimate/);
	assert.match(scoreMeaning({ likeness: 'cutout' }), /likeness of the samples/);
	assert.equal(scoreNote({ identity_available: false, likeness: 'judge', score_problem: 'Ask an admin.' }), 'The samples were not judged, or not all of them. Ask an admin.');
	assert.equal(scoreNote({ identity_available: true, likeness: 'judge', score_problem: '' }), '');
});

test('the people of the dataset found in the samples show on each row, next to their value before training', () => {
	const run = { ...answer([checkpoint('c1', 100, { person_leak: 0.412 }), checkpoint('c2', 200, { person_leak: null })]), person_leak_before: 0.05 };

	assert.deepEqual(resultGrid(run).rows.map(({ id, people }) => [id, people]), [['c2', ''], ['c1', 'People 0.41']]);
	assert.ok(resultGrid(run).rows[1].detail.some(({ text }) => text === 'People 0.41'));
	assert.match(peopleNote(run), /0\.05 before training.*Lower is better/);
	assert.doesNotMatch(peopleNote({ ...run, person_leak_before: null }), /before training/);
	assert.equal(peopleNote(answer([checkpoint('c1', 100)])), '');
	assert.match(scoreNote({ identity_available: true, people_available: false }), /no face models/);
});

test('a checkpoint can be deleted while it has its file and the run is finished', () => {
	const removable = (state) => checkpointRows(answer([checkpoint('c1', 100), checkpoint('c2', 200, { exportable: false }), merged('m1', [100, 200])], { state })).filter((row) => row.remove).map((row) => row.id);

	assert.deepEqual(removable('selecting'), ['m1', 'c1']);
	assert.deepEqual(removable('done'), ['m1', 'c1']);
	assert.deepEqual(removable('exporting'), []);
});
