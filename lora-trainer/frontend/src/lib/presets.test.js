import { test } from 'node:test';
import assert from 'node:assert/strict';
import { CUSTOM, RECOMMENDED, presetCards, presetForm, presetOf, readBasis, readPresets, refreshed } from './presets.js';
import { OPTION_NAMES, optionsOf } from './runForm.js';

const BASE = {
	...Object.fromEntries(OPTION_NAMES.map((name) => [name, 0])),
	rank: 16, max_steps: 900, checkpoint_every: 300, sample_every: 300, seed: 7, sample_prompts: ['ann woman'], images_per_prompt: 1, extra_resolutions: [768]
};
const DATA = { presets: [
	{ id: 'quick', options: { ...BASE, max_steps: 600 } },
	{ id: RECOMMENDED, options: BASE },
	{ id: 'trigger_only', options: { ...BASE, preservation: 1 } }
] };
const DATASET = { trigger_word: 'ann', class_word: 'woman' };
const ORIGIN = { options: { rank: 32, warmup_steps: 50 } };
const presets = readPresets(DATA);
const formOf = (id) => presets.find((preset) => preset.id === id).form;

test('a preset fills the whole form', () => {
	assert.deepEqual(optionsOf(formOf(RECOMMENDED)), BASE);
});

test('a preset this page does not know or without options is left out', () => {
	assert.deepEqual(readPresets({ presets: [{ id: 'later', options: BASE }, { id: 'quick' }] }), []);
	assert.deepEqual(readPresets(null), []);
});

test('the preset in use is found from the options, whatever the seed and the prompts', () => {
	for (const { id, form } of presets) assert.equal(presetOf({ ...form, seed: 99, sample_prompts: ['other'], images_per_prompt: 3 }, presets, null), id);
	assert.equal(presetOf({ ...formOf(RECOMMENDED), rank: 8 }, presets, null), CUSTOM);
	assert.equal(presetOf(null, presets, null), null);
});

test('a preset keeps the shape of the LoRA the run starts from and is still recognised', () => {
	const form = presetForm(presets[1], ORIGIN);

	assert.deepEqual([form.rank, form.warmup_steps, form.max_steps], [32, 50, 900]);
	assert.equal(presetOf(form, presets, ORIGIN), RECOMMENDED);
	assert.equal(presetOf(form, presets, null), CUSTOM);
});

test('the cards are shown without options before a model is chosen, and name the words of the dataset', () => {
	const empty = presetCards([], DATASET, null);

	assert.deepEqual(empty.map(({ id, options }) => [id, options]), [['quick', null], [RECOMMENDED, null], ['trigger_only', null]]);
	assert.match(empty[1].note, /Not measured here yet/);
	assert.match(presetCards([], { ...DATASET, recipe: 'character' }, null)[1].note, /our tests/);
	assert.match(presetCards([], { ...DATASET, recipe: 'character' }, null, true)[1].note, /Not tried yet with this model/);
	assert.match(empty[2].note, /"ann".*"woman"/);
	assert.equal(presetCards(presets, DATASET, null)[0].options.max_steps, 600);
});

test('the recommended card says when it already trains with the trigger word only', () => {
	const held = readPresets({ presets: [DATA.presets[0], { id: RECOMMENDED, options: { ...BASE, preservation: 1 } }] });
	const cards = presetCards(held, { ...DATASET, recipe: 'creature' }, null);

	assert.deepEqual(cards.map(({ id }) => id), ['quick', RECOMMENDED]);
	assert.match(cards[1].note, /Trigger word only.*"ann".*Slower steps/);
	assert.doesNotMatch(presetCards(presets, { ...DATASET, recipe: 'creature' }, null)[1].note, /Trigger word only/);
	assert.equal(presetOf(held[1].form, held, null), RECOMMENDED);
});

test('the recommended card says when its steps were set for the number of images, the other cards do not', () => {
	const basis = readBasis({ basis: { images: 30, reference_images: 17, reference_steps: 600 } });
	const notes = presetCards(presets, DATASET, null, false, basis).map(({ note }) => note);

	assert.match(notes[1], /your 30 images, from 600 for 17\. .*not measured/);
	assert.doesNotMatch(notes[0] + notes[2], /30 images/);
	assert.doesNotMatch(presetCards(presets, DATASET, null, false, { ...basis, reference_steps: 900 })[1].note, /30 images/);
});

test('what the steps start from is left out when the answer of the server lacks a part of it', () => {
	assert.equal(readBasis(null), null);
	assert.equal(readBasis({ basis: { images: 0, reference_images: 17, reference_steps: 900 } }), null);
});

test('a preset brought up to date keeps the seed and the prompts of the form', () => {
	const form = refreshed({ ...formOf(RECOMMENDED), seed: 99, sample_prompts: ['mine'], images_per_prompt: 2 }, { id: RECOMMENDED, form: formOf('quick') }, ORIGIN);

	assert.deepEqual([form.seed, form.sample_prompts, form.images_per_prompt, form.max_steps, form.rank], [99, ['mine'], 2, 600, 32]);
});

test('prompts left as they came follow a new trigger word, edited ones stay', () => {
	const before = formOf(RECOMMENDED);
	const renamed = { id: RECOMMENDED, form: { ...before, sample_prompts: ['eva woman'] } };

	assert.deepEqual(refreshed({ ...before }, renamed, null, before).sample_prompts, ['eva woman']);
	assert.deepEqual(refreshed({ ...before, sample_prompts: ['mine'] }, renamed, null, before).sample_prompts, ['mine']);
});
