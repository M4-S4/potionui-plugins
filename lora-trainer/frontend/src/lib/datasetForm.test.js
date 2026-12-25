import { test } from 'node:test';
import assert from 'node:assert/strict';
import { consentChange, datasetFields, emptyForm, formErrors, nameError, readRecipes, recipeLabel, recipeOf } from './datasetForm.js';
import { RECIPES } from './testSupport.js';

const NAME = 'The name must have 1 to 80 characters';
const TRIGGER = 'The trigger word has 2 to 32 letters, digits, underscores or hyphens';
const CLASS_WORD = 'The class word is a single line of 1 to 40 characters';
const [CHARACTER, STYLE] = RECIPES;

const valid = () => ({ ...emptyForm(RECIPES), name: 'Ann', trigger_word: 'ann_v1', class_word: 'woman', consent: true });

test('the types come from the server, one without an id or a label is left out', () => {
	assert.deepEqual(readRecipes([...RECIPES, { id: 'x' }, { label: 'X' }, null]), RECIPES);
	for (const odd of [undefined, null, 'character', {}]) assert.deepEqual(readRecipes(odd), []);
});

test('a new form starts on the first type with nothing confirmed', () => {
	assert.deepEqual(emptyForm(RECIPES), { name: '', recipe: 'character', trigger_word: '', class_word: '', consent: false });
	assert.equal(emptyForm([]).recipe, '');
});

test('a complete form has no error and sends the four fields of the server', () => {
	assert.deepEqual(formErrors(valid(), RECIPES), {});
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
	for (const word of ['ab', 'A-b_9', 'x'.repeat(32)]) assert.equal(formErrors({ ...valid(), trigger_word: word }, RECIPES).trigger_word, undefined, word);
	for (const word of ['a', 'x'.repeat(33), ' ab', 'ab ', 'a b', 'é1', 'ab\n', undefined, null, 12345]) assert.equal(formErrors({ ...valid(), trigger_word: word }, RECIPES).trigger_word, TRIGGER, word);
});

test('the class word is one line of 1 to 40 characters once trimmed', () => {
	for (const word of ['w', ' woman ', 'x'.repeat(40), 'young woman']) assert.equal(formErrors({ ...valid(), class_word: word }, RECIPES).class_word, undefined, word);
	for (const word of ['', '  ', 'x'.repeat(41), ...['\n', '\r', '\v', '\f', '\x1c', '\x1d', '\x1e', '\x85', '\u2028', '\u2029'].map((mark) => `a${mark}b`)]) assert.equal(formErrors({ ...valid(), class_word: word }, RECIPES).class_word, CLASS_WORD, word);
});

test('an unknown recipe and an unconfirmed consent are refused', () => {
	assert.deepEqual(formErrors({ ...valid(), recipe: 'landscape' }, RECIPES), { recipe: 'The recipe must be one of character, style, object, creature, clothing, place, pose' });
	assert.deepEqual(formErrors({ ...valid(), consent: false }, RECIPES), { consent: CHARACTER.consent_missing });
	assert.deepEqual(formErrors({ ...valid(), consent: 'yes' }, RECIPES), { consent: CHARACTER.consent_missing });
});

test('every wrong field is reported at once', () => {
	assert.deepEqual(Object.keys(formErrors(emptyForm(RECIPES), RECIPES)), ['name', 'trigger_word', 'class_word', 'consent']);
});

test('a recipe is shown by its label, an unknown one by its id', () => {
	assert.equal(recipeLabel(RECIPES, 'character'), 'Character');
	assert.equal(recipeLabel(RECIPES, 'style'), 'Style');
	assert.equal(recipeLabel(RECIPES, 'landscape'), 'landscape');
});

test('the consent asked is the one of the chosen type', () => {
	for (const { id, consent_missing } of RECIPES) assert.deepEqual(formErrors({ ...valid(), recipe: id, consent: false }, RECIPES), { consent: consent_missing });
	assert.equal(recipeOf(RECIPES, 'style'), STYLE);
	assert.equal(recipeOf(RECIPES, 'landscape'), CHARACTER);
	assert.equal(recipeOf([], 'style'), undefined);
});

test('changing the type asks for a consent only when the new type needs another one', () => {
	assert.equal(consentChange(RECIPES, 'style', 'creature'), '');
	assert.equal(consentChange(RECIPES, 'character', 'character'), '');
	assert.equal(consentChange(RECIPES, 'character', 'style'), STYLE.consent);
	assert.equal(consentChange(RECIPES, 'object', 'character'), CHARACTER.consent);
});
