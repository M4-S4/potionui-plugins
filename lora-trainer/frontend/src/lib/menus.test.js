import { test } from 'node:test';
import assert from 'node:assert/strict';
import { datasetGroups, fileGroups, modelGroups, nextRow, rowsOf } from './menus.js';
import { RECIPES } from './testSupport.js';

const DATASETS = [
	{ id: 'd1', name: 'Lake', recipe: 'style', images: 12, trigger_word: 'lakestyle', class_word: 'painting' },
	{ id: 'd2', name: 'Ann', recipe: 'character', images: 2, trigger_word: 'annx', class_word: 'woman' }
];
const FAMILIES = [{ id: 'moss', label: 'MOSS-Image' }, { id: 'anima', label: 'Anima' }];
const MODELS = [
	{ id: 'm1', label: 'moss.safetensors', family: 'moss', reason: '', bytes: 1024 ** 3 },
	{ id: 'm2', label: 'anima.safetensors', family: 'anima', reason: 'needs more memory', bytes: null }
];
const ids = (groups) => rowsOf(groups).map(({ id }) => id);

test('the datasets are grouped by type and found by name, type or words', () => {
	const groups = datasetGroups(DATASETS, [], '', RECIPES);

	assert.deepEqual(groups.map(({ label }) => label), ['Character', 'Style']);
	assert.deepEqual(ids(groups), ['d2', 'd1']);
	for (const query of [' LAKE ', 'style', 'painting']) assert.deepEqual(ids(datasetGroups(DATASETS, [], query, RECIPES)), ['d1'], query);
	assert.deepEqual(datasetGroups(DATASETS, [], 'zzz', RECIPES), []);
	assert.equal(rowsOf(groups)[0].text, '2 images · not trained yet');
});

test('a dataset of a type this server does not know stays in the menu under its id', () => {
	const groups = datasetGroups([...DATASETS, { ...DATASETS[0], id: 'd9', recipe: 'landscape' }], [], '', RECIPES);

	assert.deepEqual(groups.map(({ label }) => label), ['Character', 'Style', 'landscape']);
	assert.ok(ids(groups).includes('d9'));
});

test('the models are grouped by family with their size, and one this server cannot train on is disabled with its reason', () => {
	const groups = modelGroups(MODELS, FAMILIES, [{ base_model_id: 'm1' }], '');
	const [moss, anima] = rowsOf(groups);

	assert.deepEqual(groups.map(({ label }) => label), ['MOSS-Image', 'Anima']);
	assert.deepEqual([moss.aside, moss.text, moss.disabled], ['1.0 GB', '1 training here', false]);
	assert.deepEqual([anima.aside, anima.note, anima.disabled], ['', 'needs more memory', true]);
	assert.deepEqual(ids(modelGroups(MODELS, FAMILIES, [], 'moss-image')), ['m1']);
});

test('the recommended files come in their own group', () => {
	const groups = fileGroups([{ id: 'a', label: 'a' }, { id: 'b', label: 'b', recommended: true }], '');

	assert.deepEqual(groups.map(({ rows }) => rows.map(({ id }) => id)), [['b'], ['a']]);
	assert.equal(fileGroups([{ id: 'a', label: 'a' }], '').length, 1);
});

test('the arrows go round the rows that can be chosen', () => {
	const rows = [{ id: 'a' }, { id: 'b', disabled: true }, { id: 'c' }];

	assert.equal(nextRow(rows, 'a', 'ArrowDown'), 'c');
	assert.equal(nextRow(rows, 'c', 'ArrowDown'), 'a');
	assert.equal(nextRow(rows, 'a', 'ArrowUp'), 'c');
	assert.equal(nextRow(rows, null, 'ArrowDown'), 'a');
	assert.equal(nextRow(rows, null, 'ArrowUp'), 'c');
	assert.equal(nextRow([{ id: 'b', disabled: true }], null, 'ArrowDown'), null);
});
