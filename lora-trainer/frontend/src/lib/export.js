import { rowOf } from './checkpoints.js';
import { resultActions } from './runs.js';
import { DONE } from './runStates.js';
import { filled, list } from './values.js';

const NAME_LIMIT = 64;
const UNSAFE = /[^A-Za-z0-9_-]/gu;
const SEPARATOR = '-';
const EDGE_SEPARATORS = /^-+|-+$/g;
const NAME_FIRST = 'The file name starts with the name you type.';
const NAME_ERROR = `Give the model a name of 1 to ${NAME_LIMIT} letters, digits, dashes or underscores.`;
const IN_LIBRARY = 'The LoRA is now in the model library of the app, for the owner of this run.';
const TAG_BY_HAND = 'Tag its base model by hand in the model library, so the app stops warning that the LoRA has no base model.';
export const EXPORT = 'Export';
const EXPORT_ANOTHER = 'Export another checkpoint';
const ANOTHER_EXPORT = 'Another checkpoint, the merged one included, can still be exported from the full result.';
const MERGED_EXPORT = 'the merged checkpoint';

export function exportName(text) {
	const name = text.replace(UNSAFE, SEPARATOR).replace(EDGE_SEPARATORS, '');
	return { name, error: name.length >= 1 && name.length <= NAME_LIMIT ? '' : NAME_ERROR };
}

export function nameHint(text) {
	const { name, error } = exportName(text);
	if (!error) return { text: `The file name starts with ${name}.`, error: false };
	return text ? { text: error, error: true } : { text: NAME_FIRST, error: false };
}

function isExportable(checkpoint) {
	return checkpoint?.exportable !== false;
}

export function exportReady(run, checkpointId, name) {
	const listed = list(run.checkpoints).find((checkpoint) => checkpoint.id === checkpointId);
	return resultActions(run).export && Boolean(checkpointId) && isExportable(listed) && !exportName(name).error;
}

export function exportHeading(run) {
	return run.state === DONE ? EXPORT_ANOTHER : EXPORT;
}

export function exportTitle(run, checkpointId) {
	const row = rowOf(run, checkpointId);
	return row ? `${EXPORT} ${row.merged ? MERGED_EXPORT : `step ${row.step}`}` : exportHeading(run);
}

export function anotherExportNote(run) {
	const others = list(run.checkpoints).some((checkpoint) => checkpoint.id !== run.chosen_checkpoint_id && isExportable(checkpoint));
	return run.state === DONE && others ? ANOTHER_EXPORT : '';
}

export function exportNotes(exported) {
	const notes = filled(exported?.file) ? [`Saved as ${exported.file}.`, IN_LIBRARY] : [IN_LIBRARY];
	return exported?.base_model_tagged === true ? notes : [...notes, TAG_BY_HAND];
}
