import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cancelMessage, RUN_POLL_MS, hasResult, isEngaged, isLive, resultActions, resultLabel, runActions, runSummary, stepShare, waitText } from './runs.js';

const STATES = ['queued', 'preparing', 'caching', 'training', 'yielded', 'interrupted', 'selecting', 'exporting', 'done', 'failed', 'cancelled'];

const run = (fields) => ({
	id: 'r1',
	state: 'training',
	step: 0,
	intent: null,
	interrupted_by: null,
	error_code: null,
	error_message: null,
	config: { training: { max_steps: 2000 } },
	created_at: '2026-12-17 09:00:00.000000',
	started_at: null,
	finished_at: null,
	queue_position: null,
	...fields
});

test('every state of a run is told in plain words, an unknown one by its name', () => {
	const words = Object.fromEntries(STATES.map((state) => [state, runSummary(run({ state })).state]));

	assert.deepEqual(words, {
		queued: 'Waiting in the queue',
		preparing: 'Preparing',
		caching: 'Preparing the images and captions',
		training: 'Training',
		yielded: 'Paused for a generation',
		interrupted: 'Interrupted',
		selecting: 'Training finished',
		exporting: 'Exporting',
		done: 'Done',
		failed: 'Failed',
		cancelled: 'Cancelled'
	});
	assert.equal(runSummary(run({ state: 'melting' })).state, 'melting');
	assert.equal(runSummary(run({ state: 12 })).state, '');
});

test('the step is told against the steps of the run, and alone when the total is unknown', () => {
	assert.equal(runSummary(run({ step: 120 })).step, 'Step 120 of 2000');
	assert.equal(runSummary(run({ step: 0 })).step, 'Step 0 of 2000');
	for (const config of [null, {}, { training: { max_steps: '2000' } }, { training: { max_steps: 0 } }, { training: { max_steps: 2.5 } }]) {
		assert.equal(runSummary(run({ step: 7, config })).step, 'Step 7', JSON.stringify(config));
	}
	assert.equal(runSummary(run({ step: null })).step, 'Step 0 of 2000');
	assert.equal(runSummary(run({ step: -3 })).step, 'Step 0 of 2000');
});

test('a queued run tells its place in the line, counted from one', () => {
	assert.equal(runSummary(run({ state: 'queued', queue_position: 0 })).queue, 'Next in the queue');
	assert.equal(runSummary(run({ state: 'queued', queue_position: 2 })).queue, 'Position 3 in the queue');
	for (const position of [null, -1, 1.5, '1']) assert.equal(runSummary(run({ state: 'queued', queue_position: position })).queue, '', String(position));
});

test('an interrupted run tells why, with the stored message of the server', () => {
	const causes = Object.fromEntries(
		['user', 'engine', 'server', 'generation', 'gpu'].map((cause) => [cause, runSummary(run({ state: 'interrupted', interrupted_by: cause })).cause])
	);

	assert.deepEqual(causes, {
		user: 'You stopped the run. Resume it to continue from its last checkpoint.',
		engine: 'The training engine stopped answering.',
		server: 'The server stopped during the run. The run goes back to its place in the queue by itself.',
		generation: 'A generation needed the graphics card. The run goes back to its place in the queue by itself.',
		gpu: 'The graphics card did not have enough free memory to start the run.'
	});
	assert.equal(runSummary(run({ state: 'interrupted', interrupted_by: 'cosmic ray' })).cause, '');
	assert.equal(runSummary(run({ state: 'queued', interrupted_by: 'user' })).cause, '');
	assert.equal(runSummary(run({ state: 'interrupted', interrupted_by: 'gpu', error_message: 'Only 3 GB free' })).error, 'Only 3 GB free');
	assert.equal(runSummary(run({ state: 'failed', error_message: 'Out of memory' })).error, 'Out of memory');
	assert.equal(runSummary(run({ error_message: 42 })).error, '');
});

test('a stop or a cancel already asked is told until the engine ends', () => {
	assert.equal(runSummary(run({ intent: 'stop' })).intent, 'Stopping at the next step');
	assert.equal(runSummary(run({ intent: 'cancel' })).intent, 'Cancelling at the next step');
	assert.equal(runSummary(run({ intent: null })).intent, '');
});

test('only a run that gave the graphics card to a generation shows the pause banner', () => {
	for (const state of STATES) assert.equal(runSummary(run({ state })).yielded, state === 'yielded', state);
});

test('the times of the run are read from the server, a missing one is no time', () => {
	const summary = runSummary(run({ started_at: '2026-12-17 10:00:00.5', finished_at: null }));

	assert.equal(summary.created.getTime(), Date.UTC(2026, 11, 17, 9, 0, 0));
	assert.equal(summary.started.getTime(), Date.UTC(2026, 11, 17, 10, 0, 0));
	assert.equal(summary.finished, null);
});

test('a run is followed while it waits, prepares, trains or is paused for a generation', () => {
	const live = STATES.filter((state) => isLive(run({ state })));

	assert.deepEqual(live, ['queued', 'preparing', 'caching', 'training', 'yielded']);
	assert.equal(isLive(null), false);
});

test('a run interrupted by the server or a generation is still followed, as the server queues it again by itself', () => {
	const followed = ['user', 'engine', 'server', 'generation', 'gpu'].filter((cause) => isLive(run({ state: 'interrupted', interrupted_by: cause })));

	assert.deepEqual(followed, ['server', 'generation']);
});

test('each state offers only the actions the server accepts', () => {
	const offered = Object.fromEntries(STATES.map((state) => [state, runActions(run({ state }))]));

	assert.deepEqual(offered, {
		queued: { stop: false, cancel: true, resume: false, finish: false, result: false, purge: false },
		preparing: { stop: true, cancel: true, resume: false, finish: false, result: false, purge: false },
		caching: { stop: true, cancel: true, resume: false, finish: false, result: false, purge: false },
		training: { stop: true, cancel: true, resume: false, finish: false, result: false, purge: false },
		yielded: { stop: true, cancel: true, resume: false, finish: false, result: false, purge: false },
		interrupted: { stop: false, cancel: true, resume: true, finish: false, result: false, purge: false },
		selecting: { stop: false, cancel: true, resume: false, finish: false, result: true, purge: false },
		exporting: { stop: false, cancel: false, resume: false, finish: false, result: true, purge: false },
		done: { stop: false, cancel: false, resume: false, finish: false, result: true, purge: false },
		failed: { stop: false, cancel: false, resume: false, finish: false, result: false, purge: true },
		cancelled: { stop: false, cancel: false, resume: false, finish: false, result: false, purge: true }
	});
	assert.deepEqual(runActions(null), { stop: false, cancel: false, resume: false, finish: false, result: false, purge: false });
});

test('a running run whose stop is asked offers only cancel, and nothing more once cancel is asked', () => {
	assert.deepEqual(runActions(run({ state: 'training', intent: 'stop' })), { stop: false, cancel: true, resume: false, finish: false, result: false, purge: false });
	assert.deepEqual(runActions(run({ state: 'caching', intent: 'cancel' })), { stop: false, cancel: false, resume: false, finish: false, result: false, purge: false });
});

test('a followed run is read again every two seconds', () => {
	assert.equal(RUN_POLL_MS, 2000);
});

test('only a run that finished training has a result to choose from, export and clean up', () => {
	assert.deepEqual(STATES.filter((state) => hasResult(run({ state }))), ['selecting', 'exporting', 'done']);
	assert.equal(hasResult(null), false);
});

test('the way to the result says what is left to do there', () => {
	assert.deepEqual(['selecting', 'exporting', 'done'].map((state) => resultLabel(run({ state }))), ['Choose and export', 'Open the result', 'Open the result']);
});

test('the result of a run is exported while it waits for a choice, then tried and cleaned up once done', () => {
	const offered = Object.fromEntries(['selecting', 'exporting', 'done'].map((state) => [state, resultActions(run({ state }))]));

	assert.deepEqual(offered, {
		selecting: { export: true, exported: false, loadTest: false, purge: false },
		exporting: { export: false, exported: false, loadTest: false, purge: false },
		done: { export: true, exported: true, loadTest: true, purge: true }
	});
});

test('a run summary names the dataset of the run, or nothing once the dataset is gone', () => {
	assert.equal(runSummary(run({ dataset: { id: 'd1', name: 'Portraits' } })).dataset, 'Portraits');
	assert.equal(runSummary(run({ dataset: null })).dataset, '');
	assert.equal(runSummary(run({})).dataset, '');
});

test('a queued run with a delayed start says when it may start, other runs say nothing', () => {
	const delayed = runSummary({ state: 'queued', start_after: '2026-12-21 01:30:00.000000', idle_minutes: 15 });
	const timeOnly = runSummary({ state: 'queued', start_after: '2026-12-21 01:30:00.000000', idle_minutes: null });
	const idleOnly = runSummary({ state: 'queued', start_after: null, idle_minutes: 30 });
	const format = (date) => date.toISOString();

	assert.deepEqual(delayed.wait, { at: new Date(Date.UTC(2026, 11, 21, 1, 30)), idleMinutes: 15 });
	assert.equal(waitText(delayed.wait, format), 'Starts after 2026-12-21T01:30:00.000Z, once the graphics card has been free for 15 min');
	assert.equal(waitText(timeOnly.wait, format), 'Starts after 2026-12-21T01:30:00.000Z');
	assert.equal(waitText(idleOnly.wait, format), 'Starts once the graphics card has been free for 30 min');
	assert.equal(runSummary({ state: 'queued' }).wait, null);
	assert.equal(runSummary({ state: 'training', start_after: '2026-12-21 01:30:00.000000', idle_minutes: 15 }).wait, null);
	assert.equal(waitText(null, format), '');
});

test('a stopped run can be finished at its last checkpoint, unless it has none or goes back to the queue by itself', () => {
	const stopped = (fields) => runActions(run({ state: 'interrupted', interrupted_by: 'user', checkpoints: [{ id: 'c1', step: 640 }], ...fields })).finish;

	assert.equal(stopped({}), true);
	assert.equal(stopped({ interrupted_by: 'engine' }), true);
	assert.equal(stopped({ interrupted_by: 'gpu' }), true);
	assert.equal(stopped({ interrupted_by: 'server' }), false);
	assert.equal(stopped({ interrupted_by: 'generation' }), false);
	assert.equal(stopped({ checkpoints: [] }), false);
	assert.equal(stopped({ checkpoints: undefined }), false);
	assert.equal(stopped({ state: 'training' }), false);
});

test('cancelling added steps says the run keeps its checkpoints, any other cancel that it is over', () => {
	assert.match(cancelMessage({ state: 'training', finished_step: 900 }), /checkpoints of this run stay/);
	assert.match(cancelMessage({ state: 'training', finished_step: null }), /cannot be resumed/);
	assert.match(cancelMessage({ state: 'selecting', finished_step: 900 }), /cannot be resumed/);
});

test('a run holds the card only while it prepares, caches or trains', () => {
	assert.deepEqual(STATES.filter((state) => isEngaged(run({ state }))), ['preparing', 'caching', 'training']);
	assert.equal(isEngaged(null), false);
});

test('the share of the steps done stays between nothing and the whole', () => {
	assert.equal(stepShare(run({ step: 500 })), 0.25);
	assert.equal(stepShare(run({ step: 2500 })), 1);
	assert.equal(stepShare(run({ step: null })), 0);
	assert.equal(stepShare({ step: 5 }), 0);
});
