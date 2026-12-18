import { test } from 'node:test';
import assert from 'node:assert/strict';
import { emptyFeed, foldPage, lossPath, progressFigures, readEvents, sampleGroups } from './events.js';
import { emptySession } from './stages.js';

const TS = '2026-12-17T10:00:00Z';
const progress = (step, loss, fields = {}) => ({ type: 'progress', ts: TS, step, total: 100, loss, loss_ema: loss, lr: 0.0001, it_s: 1.5, vram_peak_mb: 9000, vram_reserved_mb: 9500, eta_s: 60, ...fields });
const sample = (step, index) => ({ type: 'sample', ts: TS, step, path: `samples/${String(step).padStart(6, '0')}-${index}.png`, prompt_index: index, seed: index + 1 });
const page = (events, offset) => ({ events, offset });

test('a new feed starts at the beginning of the events with nothing read', () => {
	assert.deepEqual(emptyFeed(), { offset: 0, progress: null, points: [], samples: [], journal: [], session: emptySession() });
});

test('a page moves the feed to its offset and keeps the latest progress and the loss of each step', () => {
	const feed = foldPage(emptyFeed(), 0, page([progress(1, 0.5), progress(2, 0.4, { eta_s: null })], 300));

	assert.equal(feed.offset, 300);
	assert.deepEqual(feed.progress, progress(2, 0.4, { eta_s: null }));
	assert.deepEqual(feed.points, [{ step: 1, loss: 0.5 }, { step: 2, loss: 0.4 }]);
});

test('a page read twice, or read for an offset the feed has left, changes nothing', () => {
	const first = page([progress(1, 0.5), sample(1, 0), { type: 'warning', ts: TS, message: 'Slow disk' }], 300);
	const once = foldPage(emptyFeed(), 0, first);

	assert.equal(foldPage(once, 0, first), once);
	assert.equal(foldPage(once, 120, page([progress(9, 0.1)], 400)), once);
	assert.equal(once.points.length + once.samples.length + once.journal.length, 3);
});

test('a page that cannot be read changes nothing', () => {
	const feed = emptyFeed();

	for (const broken of [null, {}, { events: [], offset: -1 }, { events: 'x', offset: 10 }, { events: [], offset: 1.5 }, { events: [progress(1, 0.5)] }]) {
		assert.equal(foldPage(feed, 0, broken), feed, JSON.stringify(broken));
	}
});

test('progress resumed from an earlier checkpoint replaces the loss of the steps trained again', () => {
	const trained = foldPage(emptyFeed(), 0, page([progress(1, 0.9), progress(2, 0.8), progress(3, 0.7)], 100));
	const resumed = foldPage(trained, 100, page([progress(2, 0.6), progress(3, 0.5)], 200));

	assert.deepEqual(resumed.points, [{ step: 1, loss: 0.9 }, { step: 2, loss: 0.6 }, { step: 3, loss: 0.5 }]);
});

test('a progress without a usable loss or step is kept as the latest progress but not drawn', () => {
	const feed = foldPage(emptyFeed(), 0, page([progress(1, 0.9), progress(2, null), progress(2.5, 0.3), progress('3', 0.3), progress(4, Number.NaN)], 100));

	assert.deepEqual(feed.points, [{ step: 1, loss: 0.9 }]);
	assert.equal(feed.progress.step, 4);
});

test('samples are named by the last part of their path, each once', () => {
	const feed = foldPage(emptyFeed(), 0, page([sample(100, 0), sample(100, 1), sample(100, 0), { type: 'sample', ts: TS, step: 100, path: 7 }, { type: 'sample', ts: TS, step: 100, path: 'samples/' }], 50));

	assert.deepEqual(feed.samples, [
		{ step: 100, name: '000100-0.png', index: 0, prompt: '' },
		{ step: 100, name: '000100-1.png', index: 1, prompt: '' }
	]);
});

test('samples are grouped by the step of their checkpoint, newest first, in the order of the prompts', () => {
	const feed = foldPage(emptyFeed(), 0, page([sample(100, 1), sample(100, 0), sample(200, 0), sample(50, 0)], 50));

	assert.deepEqual(sampleGroups(feed.samples), [
		{ step: 200, names: ['000200-0.png'], free: [] },
		{ step: 100, names: ['000100-0.png', '000100-1.png'], free: [] },
		{ step: 50, names: ['000050-0.png'], free: [] }
	]);
	assert.deepEqual(sampleGroups([]), []);
});

test('a sample drawn from a free prompt keeps its prompt and is shown after the run prompts of its step, in the order drawn', () => {
	const free = (step, index, prompt) => ({ type: 'sample', ts: TS, step, path: `samples/${step}-free-${index}.png`, prompt, seed: 1 });
	const feed = foldPage(emptyFeed(), 0, page([free(100, 0, 'zxq woman, laughing'), sample(100, 0), free(100, 1, 'zxq woman, asleep'), free(120, 0, 'zxq')], 50));

	assert.deepEqual(sampleGroups(feed.samples), [
		{ step: 120, names: [], free: [{ name: '120-free-0.png', prompt: 'zxq' }] },
		{
			step: 100,
			names: ['000100-0.png'],
			free: [
				{ name: '100-free-0.png', prompt: 'zxq woman, laughing' },
				{ name: '100-free-1.png', prompt: 'zxq woman, asleep' }
			]
		}
	]);
});

test('the journal tells phases, warnings, checkpoints, errors and the end in short lines', () => {
	const events = [
		{ type: 'started', ts: TS, resumed_step: 0, device: 'cuda' },
		{ type: 'phase', ts: TS, phase: 'caching_text' },
		{ type: 'phase', ts: TS, phase: 'caching_latents' },
		{ type: 'phase', ts: TS, phase: 'training' },
		{ type: 'phase', ts: TS, phase: 'sampling' },
		{ type: 'phase', ts: TS, phase: 'exporting' },
		{ type: 'phase', ts: TS, phase: 'dreaming' },
		progress(1, 0.5),
		{ type: 'warning', ts: TS, message: 'Nothing new to save' },
		{ type: 'warning', ts: TS },
		{ type: 'checkpoint', ts: TS, step: 250, path: 'checkpoints/000250' },
		sample(250, 0),
		{ type: 'released', ts: TS },
		{ type: 'error', ts: TS, class: 'out_of_memory' },
		{ type: 'error', ts: TS },
		{ type: 'finished', ts: TS, status: 'done', step: 2000 },
		{ type: 'finished', ts: TS, status: 'stopped', step: 300 },
		{ type: 'finished', ts: TS, status: 'yielded', step: 310 },
		{ type: 'finished', ts: TS, status: 'failed', step: 320 },
		{ type: 'finished', ts: TS, status: 'odd', step: 330 },
		{ type: 'gossip', ts: TS },
		null
	];

	assert.deepEqual(foldPage(emptyFeed(), 0, page(events, 10)).journal, [
		{ ts: TS, text: 'Caching the captions', tone: '' },
		{ ts: TS, text: 'Caching the images', tone: '' },
		{ ts: TS, text: 'Training', tone: '' },
		{ ts: TS, text: 'Drawing samples', tone: '' },
		{ ts: TS, text: 'Exporting', tone: '' },
		{ ts: TS, text: 'dreaming', tone: '' },
		{ ts: TS, text: 'Nothing new to save', tone: 'warning' },
		{ ts: TS, text: 'The engine sent a warning', tone: 'warning' },
		{ ts: TS, text: 'Checkpoint saved at step 250', tone: '' },
		{ ts: TS, text: 'Error: out of memory', tone: 'danger' },
		{ ts: TS, text: 'Error: unknown', tone: 'danger' },
		{ ts: TS, text: 'Training finished at step 2000', tone: '' },
		{ ts: TS, text: 'Stopped at step 300', tone: '' },
		{ ts: TS, text: 'Paused at step 310 to give the graphics card to a generation', tone: '' },
		{ ts: TS, text: 'Failed at step 320', tone: 'danger' },
		{ ts: TS, text: 'Ended at step 330', tone: '' }
	]);
});

test('the figures of the latest progress are formatted, and an unknown one is left out', () => {
	const read = progress(10, 0.123456, { loss_ema: 0.2, it_s: 1.234, vram_peak_mb: 9216, eta_s: 725 });

	assert.deepEqual(progressFigures(read, true), [
		{ label: 'Loss', value: '0.1235' },
		{ label: 'Smoothed loss', value: '0.2000' },
		{ label: 'Speed', value: '1.23 steps/s' },
		{ label: 'Peak memory', value: '9.0 GB' },
		{ label: 'Time left', value: '12 min 5 s' }
	]);
	assert.deepEqual(progressFigures(progress(10, null, { loss_ema: '0.2', it_s: null, vram_peak_mb: -1, eta_s: null }), true), []);
	assert.deepEqual(progressFigures(null, true), []);
});

test('a run that no longer moves keeps its losses and its peak memory, not a speed nor a time left', () => {
	const read = progress(10, 0.5, { loss_ema: 0.4, it_s: 2, vram_peak_mb: 1024, eta_s: 30 });

	assert.deepEqual(progressFigures(read, false).map((figure) => figure.label), ['Loss', 'Smoothed loss', 'Peak memory']);
	assert.deepEqual(progressFigures(read).map((figure) => figure.label), ['Loss', 'Smoothed loss', 'Peak memory']);
});

test('the events are read page after page while pages come back full', async () => {
	const asked = [];
	const pages = {
		0: page(Array.from({ length: 2000 }, (_, index) => progress(index + 1, 0.5)), 5000),
		5000: page([progress(2001, 0.4)], 5100)
	};

	const { feed, error } = await readEvents(async (offset) => (asked.push(offset), { ok: true, data: pages[offset] }), emptyFeed());

	assert.deepEqual(asked, [0, 5000]);
	assert.equal(error, null);
	assert.equal(feed.offset, 5100);
	assert.equal(feed.points.length, 2001);
});

test('reading the events stops on a refusal and keeps what was read', async () => {
	const start = foldPage(emptyFeed(), 0, page([progress(1, 0.5)], 100));
	const refusal = { code: 'events_unreadable', message: 'The events of this run cannot be read', status: 409 };

	const { feed, error } = await readEvents(async () => ({ ok: false, error: refusal }), start);

	assert.equal(feed, start);
	assert.deepEqual(error, refusal);
});

test('a refusal after a first full page keeps that page', async () => {
	const refusal = { code: 'events_unreadable', message: 'The events of this run cannot be read', status: 409 };
	const first = page(Array.from({ length: 2000 }, (_, index) => progress(index + 1, 0.5)), 5000);

	const { feed, error } = await readEvents(async (offset) => (offset ? { ok: false, error: refusal } : { ok: true, data: first }), emptyFeed());

	assert.equal(feed.offset, 5000);
	assert.equal(feed.points.length, 2000);
	assert.deepEqual(error, refusal);
});

test('a full page that cannot be read ends the reading', async () => {
	let calls = 0;
	const full = { events: Array.from({ length: 2000 }, () => progress(1, 0.5)), offset: 'end' };

	const { feed } = await readEvents(async () => (calls++, { ok: true, data: full }), emptyFeed());

	assert.equal(calls, 1);
	assert.deepEqual(feed, emptyFeed());
});

test('the loss curve has no line without points, and a flat line for one point or a flat series', () => {
	assert.equal(lossPath([], 100, 40), '');
	assert.equal(lossPath([{ step: 5, loss: 0.3 }], 100, 40), 'M0,20L100,20');
	assert.equal(lossPath([{ step: 1, loss: 0.3 }, { step: 3, loss: 0.3 }, { step: 5, loss: 0.3 }], 100, 40), 'M0,20L50,20L100,20');
});

test('the loss curve spans the box, the highest loss at the top', () => {
	assert.equal(lossPath([{ step: 0, loss: 1 }, { step: 1, loss: 0.5 }, { step: 4, loss: 0 }], 100, 40), 'M0,0L25,20L100,40');
	assert.equal(lossPath([{ step: 0, loss: 0.3 }, { step: 3, loss: 0.1 }], 90, 30), 'M0,0L90,30');
	assert.equal(lossPath([{ step: 0, loss: 1 }, { step: 3, loss: 0.5 }], 10, 10), 'M0,0L10,10');
	assert.equal(lossPath([{ step: 0, loss: 3 }, { step: 1, loss: 2 }, { step: 3, loss: 0 }], 10, 9), 'M0,0L3.33,3L10,9');
});

test('a long loss curve is drawn with at most 500 points, the first and the last among them', () => {
	const points = Array.from({ length: 1999 }, (_, index) => ({ step: index, loss: (1998 - index) / 1998 }));
	const path = lossPath(points, 1998, 10);
	const commands = path.split(/[ML]/).filter(Boolean);

	assert.equal(commands.length, 500);
	assert.equal(commands[0], '0,0');
	assert.equal(commands.at(-1), '1998,10');
	assert.equal(lossPath(points.slice(0, 500), 499, 10).split('L').length, 500);
	assert.equal(lossPath([...points.slice(0, 1998), { step: 1998, loss: 5 }], 1998, 10).split('L').at(-1), '1998,0');
});

test('the feed follows the stages of the latest engine session, and counts stay out of the journal', () => {
	const events = [
		{ type: 'started', ts: TS, resumed_step: null, device: 'cuda' },
		{ type: 'phase', ts: TS, phase: 'caching_text' },
		{ type: 'count', ts: TS, phase: 'caching_text', done: 0, total: 3 },
		{ type: 'count', ts: TS, phase: 'caching_text', done: 1, total: 3 }
	];
	const feed = foldPage(emptyFeed(), 0, page(events, 40));

	assert.deepEqual(feed.session.entries.map((entry) => [entry.phase, entry.done, entry.total]), [['caching_text', 1, 3]]);
	assert.deepEqual(feed.journal.map((entry) => entry.text), ['Caching the captions']);
});
