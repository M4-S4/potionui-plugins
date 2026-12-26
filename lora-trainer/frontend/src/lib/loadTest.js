import { rowOf } from './checkpoints.js';
import { exportReady } from './export.js';
import { IMAGE, mediaFile } from './media.js';
import { resultActions } from './runs.js';
import { PART, idOf, list, textOf } from './values.js';

export const LOAD_TEST_POLL_MS = 3000;
const START_TEST = 'Test the LoRA with a short generation';
const TEST = 'Test';
const EXPORT_AND_TEST = 'Export and test';
const TEST_AGAIN = 'Test again';
const IMAGE_MIME = 'image/';
const COMPLETED = 'completed';
const STATUSES = {
	pending: { text: 'The test generation is waiting to start.', live: true },
	running: { text: 'The test generation is running.', live: true },
	[COMPLETED]: { text: 'The test generation finished.', action: TEST_AGAIN },
	failed: { text: 'The test generation failed.', action: TEST_AGAIN },
	cancelled: { text: 'The test generation was cancelled.', action: TEST_AGAIN },
	unknown: { text: 'The test generation can no longer be found.', action: TEST_AGAIN }
};

export function loadTestState(loadTest) {
	if (!loadTest) return { text: '', action: START_TEST, live: false };
	return { text: loadTest.status, action: '', live: false, ...STATUSES[loadTest.status] };
}

export function testAction(run, checkpointId, name) {
	const row = rowOf(run, checkpointId);
	if (!row) return { label: TEST, exportFirst: false, ready: false };
	const idle = !loadTestState(run.load_test).live;
	const actions = resultActions(run);
	if (row.chosen && actions.loadTest && run.output_model_id) return { label: TEST, exportFirst: false, ready: actions.export && idle };
	return { label: EXPORT_AND_TEST, exportFirst: true, ready: exportReady(run, checkpointId, name) && idle };
}

export function testView(run) {
	const loadTest = run?.load_test;
	if (!loadTest) return null;
	const row = rowOf(run, run.chosen_checkpoint_id);
	return {
		title: row ? `${TEST}${PART}${row.label}` : TEST,
		text: loadTestState(loadTest).text,
		generationId: loadTest.generation_id,
		completed: loadTest.status === COMPLETED
	};
}

function isImageFile(file) {
	return textOf(file?.file_type).toLowerCase() === IMAGE || textOf(file?.mime_type).startsWith(IMAGE_MIME);
}

export function testImage(generation) {
	const id = idOf(list(generation?.files).find(isImageFile)?.id);
	return id ? { src: mediaFile(id, 'medium'), href: mediaFile(id) } : null;
}
