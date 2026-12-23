import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resultGrid } from './checkpoints.js';
import { anotherExportNote, exportHeading, exportName, exportNotes, exportReady, exportTitle, nameHint } from './export.js';
import { answer, checkpoint, merged } from './testSupport.js';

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

test('the export section names the picked checkpoint, and keeps its heading while none is picked', () => {
	const steps = [checkpoint('c1', 100), merged('m1', [100, 200])];

	assert.equal(exportTitle(answer(steps), 'c1'), 'Export step 100');
	assert.equal(exportTitle(answer(steps), 'm1'), 'Export the merged checkpoint');
	assert.equal(exportTitle(answer(steps), null), 'Export');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), null), 'Export another checkpoint');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), 'gone'), 'Export another checkpoint');
	assert.equal(exportTitle(answer(steps, { state: 'done' }), 'c1'), 'Export step 100');
});

test('under the name field the start of the file name is told, or why the name is refused once something is typed', () => {
	assert.deepEqual(nameHint(''), { text: 'The file name starts with the name you type.', error: false });
	assert.deepEqual(nameHint('Ann v2'), { text: 'The file name starts with Ann-v2.', error: false });
	assert.deepEqual(nameHint('!!'), { text: 'Give the model a name of 1 to 64 letters, digits, dashes or underscores.', error: true });
	assert.deepEqual(nameHint(' '), { text: 'Give the model a name of 1 to 64 letters, digits, dashes or underscores.', error: true });
});
