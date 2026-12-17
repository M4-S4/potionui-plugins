import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createPoller } from './poller.js';

const DELAY = 2000;

function clock() {
	const set = [];
	const cleared = [];
	let next = 1;
	return {
		set,
		cleared,
		timers: {
			set(callback, delay) {
				set.push({ id: next, callback, delay });
				return next++;
			},
			clear(id) {
				cleared.push(id);
			}
		}
	};
}

function steps() {
	const waiting = [];
	const step = () => new Promise((resolve) => waiting.push(resolve));
	return { step, waiting, finish: (live) => waiting.shift()(live) };
}

const settled = () => new Promise((resolve) => setImmediate(resolve));

test('a poll runs one step and plans the next one only while the step says the run is live', async () => {
	const time = clock();
	const work = steps();
	const poller = createPoller(work.step, time.timers, DELAY);

	poller.poll();
	work.finish(true);
	await settled();

	assert.deepEqual(time.set.map((timer) => timer.delay), [DELAY]);

	time.set[0].callback();
	work.finish(false);
	await settled();

	assert.equal(time.set.length, 1);
});

test('a poll asked during a step runs once the step is over, however many times it was asked', async () => {
	const time = clock();
	const work = steps();
	const poller = createPoller(work.step, time.timers, DELAY);

	poller.poll();
	poller.poll();
	poller.poll();

	assert.equal(work.waiting.length, 1);

	work.finish(true);
	await settled();

	assert.equal(work.waiting.length, 1);
	assert.equal(time.set.length, 0);

	work.finish(true);
	await settled();

	assert.equal(work.waiting.length, 0);
	assert.equal(time.set.length, 1);
});

test('a poll asked by hand cancels the planned one', async () => {
	const time = clock();
	const work = steps();
	const poller = createPoller(work.step, time.timers, DELAY);

	poller.poll();
	work.finish(true);
	await settled();
	poller.poll();

	assert.ok(time.cleared.includes(time.set[0].id));
});

test('a closed poller cancels the planned poll and starts no step', async () => {
	const time = clock();
	const work = steps();
	const poller = createPoller(work.step, time.timers, DELAY);

	poller.poll();
	work.finish(true);
	await settled();

	assert.equal(poller.closed(), false);
	assert.equal(time.cleared.includes(time.set[0].id), false);

	poller.close();
	poller.poll();

	assert.equal(poller.closed(), true);
	assert.ok(time.cleared.includes(time.set[0].id));
	assert.equal(work.waiting.length, 0);
});

test('a poller closed during a step plans nothing when the step ends, asked again or not', async () => {
	for (const askedAgain of [false, true]) {
		const time = clock();
		const work = steps();
		const poller = createPoller(work.step, time.timers, DELAY);

		poller.poll();
		if (askedAgain) poller.poll();
		poller.close();
		work.finish(true);
		await settled();

		assert.equal(work.waiting.length, 0);
		assert.equal(time.set.length, 0);
	}
});
