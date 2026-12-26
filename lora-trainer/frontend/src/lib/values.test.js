import { test } from 'node:test';
import assert from 'node:assert/strict';
import { above, countOf, counted, filled, idOf, isObject, list, percentOf, positive, rounded, textOf, whole } from './values.js';

const VALUES = [undefined, null, '', 'a', '3', 0, 1, -1, 2.5, NaN, Infinity, true, [], ['a'], {}, { a: 1 }];
const accepted = (check) => VALUES.filter(check);

test('each check accepts only the values it is named after', () => {
	assert.deepEqual(accepted(isObject), [{}, { a: 1 }]);
	assert.deepEqual(accepted(filled), ['a', '3']);
	assert.deepEqual(accepted(above), [1, 2.5]);
	assert.deepEqual(accepted(whole), [0, 1]);
	assert.deepEqual(accepted(positive), [1]);
});

test('a value of another kind reads as an empty one', () => {
	assert.deepEqual([3, 0, -3, 1.5, '3', null].map(countOf), [3, 0, 0, 0, 0, 0]);
	assert.deepEqual([['a'], [], 'a', null, undefined].map(list), [['a'], [], [], [], []]);
	assert.deepEqual(['a', '', 3, null, undefined].map(textOf), ['a', '', '', '', '']);
});

test('an identifier is a text or a number, and is given as a text', () => {
	assert.deepEqual(['a', '', 7, 0, NaN, null, {}].map(idOf), ['a', null, '7', '0', null, null, null]);
});

test('an amount is followed by its unit, singular only for one', () => {
	assert.deepEqual([0, 1, 2].map((amount) => counted(amount, 'image', 'images')), ['0 images', '1 image', '2 images']);
});

test('a share is given in percent with two decimals, between none and all', () => {
	assert.equal(rounded(1.23456), 1.23);
	assert.deepEqual([0, 0.12345, 1, -1, 7].map(percentOf), [0, 12.35, 100, 0, 100]);
});
