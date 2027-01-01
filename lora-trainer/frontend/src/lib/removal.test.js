import { test } from 'node:test';
import assert from 'node:assert/strict';
import { removalConfirm, removalLabel } from './removal.js';
import { answer, checkpoint, merged } from './testSupport.js';

const MB = 1024 * 1024;
const STAYS = 'The samples and the scores stay. This cannot be undone.';
const steps = [checkpoint('c1', 100, { bytes: 50 * MB }), checkpoint('c2', 200, { bytes: 50 * MB }), checkpoint('c3', 300, { bytes: 150 * MB }), merged('m1', [200, 300])];
const run = (extra) => ({ ...answer(steps, { state: 'done', chosen_checkpoint_id: null, ...extra }), extension: { step: 300, refusal: null } });

test('deleting an older step asks first with its size and says what stays', () => {
	assert.deepEqual(removalConfirm(run(), ['c1']), { title: 'Delete step 100', message: `Free 50.0 MB? ${STAYS}`, variant: 'danger', confirmLabel: 'Delete' });
});

test('deleting several steps names them and adds their sizes', () => {
	const { title, message } = removalConfirm(run(), ['c1', 'c2']);

	assert.deepEqual([title, message], ['Delete 2 checkpoints', `Free 100.0 MB? Goes: step 200, step 100. ${STAYS}`]);
	assert.deepEqual([removalLabel(1), removalLabel(2)], ['Delete 1 step', 'Delete 2 steps']);
});

test('deleting the last step says that no step can be added, and the merge that ends on it does not', () => {
	assert.match(removalConfirm(run(), ['c3']).message, /Add steps will no longer be possible/);
	assert.doesNotMatch(removalConfirm(run(), ['m1']).message, /Add steps/);
	assert.equal(removalConfirm(run(), ['m1']).title, 'Delete the merged checkpoint');
	assert.doesNotMatch(removalConfirm({ ...run(), extension: { step: null, refusal: 'No.' } }, ['c3']).message, /Add steps/);
});

test('deleting the exported checkpoint says that the exported file stays', () => {
	assert.match(removalConfirm(run({ chosen_checkpoint_id: 'c2' }), ['c2']).message, /The file you exported stays among the models/);
	assert.doesNotMatch(removalConfirm(run({ chosen_checkpoint_id: 'c2' }), ['c1']).message, /exported/);
});

test('deleting all that is left says that nothing will be left to export', () => {
	const last = { ...run(), checkpoints: [steps[0], { ...steps[1], exportable: false, bytes: 0 }] };

	assert.match(removalConfirm(last, ['c1']).message, /No checkpoint will be left to export/);
	assert.doesNotMatch(removalConfirm(run(), ['c1']).message, /No checkpoint/);
});
