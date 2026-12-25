import { test } from 'node:test';
import assert from 'node:assert/strict';
import { RECIPES, consentChange, datasetFields, emptyForm, formErrors, nameError, recipeLabel, recipeOf } from './datasetForm.js';

const NAME = 'The name must have 1 to 80 characters';
const TRIGGER = 'The trigger word has 2 to 32 letters, digits, underscores or hyphens';
const CLASS_WORD = 'The class word is a single line of 1 to 40 characters';
const CONSENT = 'Confirm that the person in the images agreed to this training';

const valid = () => ({ ...emptyForm(), name: 'Ann', trigger_word: 'ann_v1', class_word: 'woman', consent: true });

test('the recipes offered are Character, Style and Object, and a new form starts on Character with nothing confirmed', () => {
	assert.deepEqual(RECIPES.map((recipe) => [recipe.id, recipe.label]), [['character', 'Character'], ['style', 'Style'], ['object', 'Object']]);
	assert.deepEqual(emptyForm(), { name: '', recipe: 'character', trigger_word: '', class_word: '', consent: false });
});

test('a complete form has no error and sends the four fields of the server', () => {
	assert.deepEqual(formErrors(valid()), {});
	assert.deepEqual(datasetFields(valid()), { name: 'Ann', recipe: 'character', trigger_word: 'ann_v1', class_word: 'woman' });
});

test('the name is 1 to 80 characters once trimmed, counted as characters', () => {
	assert.equal(nameError('   '), NAME);
	assert.equal(nameError(''), NAME);
	assert.equal(nameError('a'), '');
	assert.equal(nameError(`  ${'a'.repeat(80)}  `), '');
	assert.equal(nameError('a'.repeat(81)), NAME);
	assert.equal(nameError('😀'.repeat(80)), '');
	assert.equal(nameError(undefined), NAME);
});

test('the trigger word is 2 to 32 letters, digits, underscores or hyphens, untrimmed', () => {
	for (const word of ['ab', 'A-b_9', 'x'.repeat(32)]) assert.equal(formErrors({ ...valid(), trigger_word: word }).trigger_word, undefined, word);
	for (const word of ['a', 'x'.repeat(33), ' ab', 'ab ', 'a b', 'é1', 'ab\n', undefined, null, 12345]) assert.equal(formErrors({ ...valid(), trigger_word: word }).trigger_word, TRIGGER, word);
});

test('the class word is one line of 1 to 40 characters once trimmed', () => {
	for (const word of ['w', ' woman ', 'x'.repeat(40), 'young woman']) assert.equal(formErrors({ ...valid(), class_word: word }).class_word, undefined, word);
	for (const word of ['', '  ', 'x'.repeat(41), ...['\n', '\r', '\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'].map((mark) => `a${mark}b`)]) assert.equal(formErrors({ ...valid(), class_word: word }).class_word, CLASS_WORD, word);
});

test('an unknown recipe and an unconfirmed consent are refused', () => {
	assert.deepEqual(formErrors({ ...valid(), recipe: 'landscape' }), { recipe: 'The recipe must be one of character, style, object' });
	assert.deepEqual(formErrors({ ...valid(), consent: false }), { consent: CONSENT });
	assert.deepEqual(formErrors({ ...valid(), consent: 'yes' }), { consent: CONSENT });
});

test('every wrong field is reported at once', () => {
	assert.deepEqual(Object.keys(formErrors(emptyForm())), ['name', 'trigger_word', 'class_word', 'consent']);
});

test('a recipe is shown by its label, an unknown one by its id', () => {
	assert.equal(recipeLabel('character'), 'Character');
	assert.equal(recipeLabel('style'), 'Style');
	assert.equal(recipeLabel('landscape'), 'landscape');
});

test('a style or object dataset asks to confirm the right to use the images, not the consent of a person', () => {
	for (const id of ['style', 'object']) {
		assert.deepEqual(formErrors({ ...valid(), recipe: id, consent: false }), { consent: 'Confirm that you may train on these images' });
		assert.match(recipeOf(id).consent, /^I may use the images/);
	}
	assert.match(recipeOf('character').consent, /agreed to have a LoRA trained on their likeness/);
	assert.equal(recipeOf('landscape').id, 'character');
});

test('changing the type asks for a consent only when the new type needs another one', () => {
	assert.equal(consentChange('style', 'object'), '');
	assert.equal(consentChange('character', 'character'), '');
	assert.equal(consentChange('character', 'style'), RECIPES[1].consent);
	assert.equal(consentChange('object', 'character'), RECIPES[0].consent);
});
