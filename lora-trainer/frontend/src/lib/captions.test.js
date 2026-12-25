import { test } from 'node:test';
import assert from 'node:assert/strict';
import { canResume, isFailed, isRunning, jobLine, jobPercent, modelStyleNote, nextJob, otherTypeNote, readJob, readWriter, startBlocker, styleHelp, styleLabel, stylePlaceholder } from './captions.js';
import { RECIPES } from './testSupport.js';

const job = (fields) => readJob({ state: 'idle', total: 0, done: 0, failed: 0, error: null, template: 'ann woman, ', ...fields });

test('the job of the server is read with its error message and the caption template', () => {
	assert.deepEqual(readJob({ state: 'failed', total: 5, done: 2, failed: 1, error: { code: 'x', message: 'The model went away' }, template: 'ann woman, ' }), {
		state: 'failed',
		total: 5,
		done: 2,
		failed: 1,
		error: 'The model went away',
		template: 'ann woman, ',
		style: 'prose',
		styles: ['prose']
	});
	assert.deepEqual(readJob(null), { state: 'idle', total: 0, done: 0, failed: 0, error: '', template: '', style: 'prose', styles: ['prose'] });
	assert.deepEqual(readJob({ state: 'running', total: -1, done: 2.5, failed: '1' }), { state: 'running', total: 0, done: 0, failed: 0, error: '', template: '', style: 'prose', styles: ['prose'] });
});

test('the progress counts the images captioned and those that failed', () => {
	assert.equal(jobPercent(job({ state: 'running', total: 8, done: 1, failed: 1 })), 25);
	assert.equal(jobPercent(job({ state: 'running', total: 3, done: 1 })), 33);
	assert.equal(jobPercent(job({ state: 'running', total: 0 })), 0);
});

test('only a running job can be cancelled', () => {
	assert.equal(isRunning(job({ state: 'running' })), true);
	for (const state of ['idle', 'done', 'cancelled', 'failed']) assert.equal(isRunning(job({ state })), false, state);
});

test('a failed job is told apart from a cancelled one', () => {
	assert.equal(isFailed(job({ state: 'failed' })), true);
	for (const state of ['idle', 'running', 'done', 'cancelled']) assert.equal(isFailed(job({ state })), false, state);
});

test('a cancelled or failed job resumes while active images still have no caption', () => {
	assert.equal(canResume(job({ state: 'cancelled' }), 2), true);
	assert.equal(canResume(job({ state: 'failed' }), 1), true);
	assert.equal(canResume(job({ state: 'cancelled' }), 0), false);
	for (const state of ['idle', 'done', 'running']) assert.equal(canResume(job({ state }), 3), false, state);
});

test('captioning cannot start without a vision model, with the message of the core, or with nothing to caption', () => {
	assert.equal(startBlocker(readWriter({ available: false, message: 'No language model with vision is available to you.' }), 4), 'No language model with vision is available to you.');
	assert.equal(startBlocker(readWriter({ available: true, message: '' }), 0), 'Every active image already has a caption');
	assert.equal(startBlocker(readWriter({ available: true, message: '' }), 1), '');
});

test('a writer answer that cannot be read counts as unavailable, with a message', () => {
	assert.deepEqual(readWriter(null), { available: false, message: 'Captions cannot be written automatically on this server' });
	assert.equal(readWriter({ available: 'no', message: 'Busy' }).available, false);
	assert.deepEqual(readWriter({ available: true, message: 'ignored' }), { available: true, message: 'ignored' });
});

test('the line under the captioning buttons tells where the job stands', () => {
	assert.equal(jobLine(job({})), '');
	assert.equal(jobLine(job({ state: 'running', total: 6, done: 2 })), 'Writing captions: 2 of 6 images');
	assert.equal(jobLine(job({ state: 'running', total: 6, done: 2, failed: 1 })), 'Writing captions: 3 of 6 images, 1 could not be captioned');
	assert.equal(jobLine(job({ state: 'done', total: 6, done: 6 })), 'Captions written: 6 of 6 images');
	assert.equal(jobLine(job({ state: 'done', total: 6, done: 4, failed: 2 })), 'Captions written: 4 of 6 images, 2 could not be captioned');
	assert.equal(jobLine(job({ state: 'cancelled', total: 6, done: 3 })), 'Captioning cancelled after 3 of 6 images');
	assert.equal(jobLine(readJob({ state: 'failed', total: 6, error: { message: 'The model went away' } })), 'The model went away');
	assert.equal(jobLine(readJob({ state: 'failed', total: 6, error: null })), 'Captioning stopped on an error');
});

test('a job answer without the template keeps the template already known', () => {
	const known = job({ state: 'idle' });

	assert.deepEqual(nextJob(known, { state: 'running', total: 4, done: 0, failed: 0, error: null }), { ...job({ state: 'running', total: 4 }) });
	assert.equal(nextJob(known, { state: 'running', template: 'bob man, ' }).template, 'bob man, ');
});

test('the styles the server offers are kept through the answers that leave them out, and name the captions of a job once there are several', () => {
	const known = job({ styles: ['prose', 'tags'] });
	const next = nextJob(known, { state: 'running', style: 'tags', total: 4, done: 1 });

	assert.deepEqual(next.styles, ['prose', 'tags']);
	assert.equal(jobLine(next), 'Tags. Writing captions: 1 of 4 images');
	assert.equal(jobLine(job({ state: 'running', total: 4, done: 1 })), 'Writing captions: 1 of 4 images');
	assert.equal(jobLine(known), '');
});

test('a stopped job is resumed only in the style it was writing', () => {
	const stopped = job({ state: 'cancelled', style: 'tags', total: 4 });

	assert.equal(canResume(stopped, 2, 'tags'), true);
	assert.equal(canResume(stopped, 2, 'prose'), false);
});

test('each style has a name and an example of its captions, and an unknown one shows its own name', () => {
	assert.deepEqual([styleLabel('prose'), styleLabel('tags'), styleLabel('haiku')], ['Prose', 'Tags', 'haiku']);
	assert.match(stylePlaceholder('tags'), /^1girl, /);
	assert.equal(stylePlaceholder('haiku'), '');
});

test('each caption style has its own label, example and advice, and an unknown one has none', () => {
	const styles = ['prose', 'tags', 'json'];

	for (const read of [styleLabel, stylePlaceholder, styleHelp]) assert.equal(new Set(styles.map(read)).size, styles.length);
	assert.equal(styleLabel('json'), 'JSON');
	assert.match(styleHelp('json'), /high_level_description/);
	assert.equal(styleHelp('haiku'), '');
});

test('the captions panel says whether the chosen model trains on the style shown', () => {
	assert.match(modelStyleNote('tags', 'tags', 'Anima'), /^Anima.*trains on these\.$/);
	assert.match(modelStyleNote('tags', 'prose', 'MOSS-Image'), /^MOSS-Image.*trains on the Prose captions instead\.$/);
	assert.equal(modelStyleNote('tags', 'prose', ''), '');
});

test('captions written for other types are counted and those types named once', () => {
	assert.equal(otherTypeNote([], RECIPES, 'creature'), '');
	assert.match(otherTypeNote(['character'], RECIPES, 'creature'), /^1 caption was written for the type Character, .* Animal should leave out/);
	assert.match(otherTypeNote(['character', 'style', 'character'], RECIPES, 'creature'), /^3 captions were written for the type Character and Style,/);
});
