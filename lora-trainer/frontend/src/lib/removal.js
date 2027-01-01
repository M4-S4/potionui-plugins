import { resultGrid } from './checkpoints.js';
import { formatBytes } from './format.js';
import { above, counted, list } from './values.js';

const NONE_LEFT = 'No checkpoint will be left to export.';
const ENDS_TRAINING = 'Add steps will no longer be possible, because the training goes on from the last step.';
const EXPORTED_STAYS = 'The file you exported stays among the models, but this checkpoint can no longer be exported under another name.';
const STAYS = 'The samples and the scores stay. This cannot be undone.';

const nameOf = (row) => (row.merged ? 'the merged checkpoint' : `step ${row.step}`);

export function removalLabel(count) {
	return `Delete ${counted(count, 'step', 'steps')}`;
}

export function removalConfirm(run, checkpointIds) {
	const kept = resultGrid(run).rows.filter((row) => row.exportable);
	const going = kept.filter((row) => checkpointIds.includes(row.id));
	const size = formatBytes(list(run.checkpoints).filter(({ id }) => checkpointIds.includes(id)).reduce((total, { bytes }) => total + (above(bytes) ? bytes : 0), 0) || null);
	const title = going.length === 1 ? `Delete ${nameOf(going[0])}` : `Delete ${counted(going.length, 'checkpoint', 'checkpoints')}`;
	const resumes = Number.isInteger(run.extension?.step) && going.some((row) => !row.merged && row.step === run.extension.step);
	const message = [
		size && `Free ${size}?`,
		going.length > 1 && `Goes: ${going.map(nameOf).join(', ')}.`,
		going.some((row) => row.chosen) && EXPORTED_STAYS,
		resumes && ENDS_TRAINING,
		going.length === kept.length && NONE_LEFT,
		STAYS
	];
	return { title, message: message.filter(Boolean).join(' '), variant: 'danger', confirmLabel: 'Delete' };
}
