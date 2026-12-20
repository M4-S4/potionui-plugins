import { test } from 'node:test';
import assert from 'node:assert/strict';
import { eventTime, formatBytes, formatDuration, profileName, sampleProfileNote, serverTime } from './format.js';

process.env.TZ = 'Asia/Tokyo';

test('a size is shown in the largest binary unit under it, with one decimal', () => {
	assert.equal(formatBytes(0), '0 B');
	assert.equal(formatBytes(1023), '1023 B');
	assert.equal(formatBytes(1024), '1.0 KB');
	assert.equal(formatBytes(1536), '1.5 KB');
	assert.equal(formatBytes(1024 ** 2 * 3.25), '3.3 MB');
	assert.equal(formatBytes(1024 ** 3 * 120.44), '120.4 GB');
	assert.equal(formatBytes(1024 ** 4 * 2), '2.0 TB');
	assert.equal(formatBytes(1024 ** 5), '1024.0 TB');
});

test('a size that is not a count of bytes shows nothing', () => {
	for (const value of [-1, Number.NaN, Number.POSITIVE_INFINITY, '1024', null, undefined]) assert.equal(formatBytes(value), '', String(value));
});

test('a duration is shown in hours and minutes, minutes and seconds, or seconds', () => {
	assert.equal(formatDuration(0), '0 s');
	assert.equal(formatDuration(44.6), '45 s');
	assert.equal(formatDuration(59), '59 s');
	assert.equal(formatDuration(60), '1 min 0 s');
	assert.equal(formatDuration(725), '12 min 5 s');
	assert.equal(formatDuration(3599), '59 min 59 s');
	assert.equal(formatDuration(3600), '1 h 0 min');
	assert.equal(formatDuration(3600 * 26 + 300 + 59), '26 h 5 min');
});

test('a duration that is unknown shows nothing', () => {
	for (const value of [null, undefined, -1, Number.NaN, '60']) assert.equal(formatDuration(value), '', String(value));
});

test('a time of the server is read as universal time', () => {
	assert.equal(serverTime('2026-12-17 10:04:05.123456')?.getTime(), Date.UTC(2026, 11, 17, 10, 4, 5));
	assert.equal(serverTime('2026-01-02 03:04:05')?.getTime(), Date.UTC(2026, 0, 2, 3, 4, 5));
});

test('a missing or unreadable time is no time', () => {
	for (const value of [null, undefined, '', 'yesterday', '2026-12-17', 'x2026-12-17 10:04:05', '2026-12-17 10:04:05Z', 20261217]) assert.equal(serverTime(value), null, String(value));
});

test('the time of an engine event is read from its text, an unreadable one is no time', () => {
	assert.equal(eventTime('2026-12-17T10:04:05.120Z')?.getTime(), Date.UTC(2026, 11, 17, 10, 4, 5, 120));
	for (const value of [null, undefined, 'soon', 1765965845]) assert.equal(eventTime(value), null, String(value));
});

test('a profile name is shown with its first letter in capitals and spaces for underscores', () => {
	assert.equal(profileName('very_fast'), 'Very fast');
	assert.equal(profileName(''), '');
	assert.equal(profileName(null), '');
});

test('the samples of a run name their profile and steps, nothing for a run made before profiles were stored', () => {
	assert.equal(sampleProfileNote({ profile: 'faithful', steps: 50 }), 'Samples drawn with the Faithful profile, 50 steps each.');
	assert.equal(sampleProfileNote({ steps: 50 }), '');
	assert.equal(sampleProfileNote(undefined), '');
});
