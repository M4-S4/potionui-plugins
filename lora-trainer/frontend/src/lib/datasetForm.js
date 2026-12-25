import { textOf } from './values.js';

const PERSON_CONSENT = 'The person shown in the images of this dataset agreed to have a LoRA trained on their likeness.';
const RIGHTS_CONSENT = 'I may use the images of this dataset to train a LoRA on them.';

export const RECIPES = [
	{ id: 'character', label: 'Character', consent: PERSON_CONSENT, classHint: 'What the subject is, such as woman, man or dog.' },
	{ id: 'style', label: 'Style', consent: RIGHTS_CONSENT, classHint: 'What the style is, such as painting, illustration or photo.' },
	{ id: 'object', label: 'Object', consent: RIGHTS_CONSENT, classHint: 'What the object is, such as bag, chair or car.' }
];

const NAME_MAX = 80;
const CLASS_WORD_MAX = 40;
const TRIGGER_WORD = /^[A-Za-z0-9_-]{2,32}$/;
const LINE_BREAK = /[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/;
const MESSAGES = {
	name: `The name must have 1 to ${NAME_MAX} characters`,
	recipe: `The recipe must be one of ${RECIPES.map((recipe) => recipe.id).join(', ')}`,
	trigger_word: 'The trigger word has 2 to 32 letters, digits, underscores or hyphens',
	class_word: `The class word is a single line of 1 to ${CLASS_WORD_MAX} characters`,
	consent: 'Confirm that the person in the images agreed to this training'
};
const RIGHTS_MESSAGE = 'Confirm that you may train on these images';

function trimmed(value) {
	return textOf(value).trim();
}

function fits(value, max) {
	const length = [...value].length;
	return length >= 1 && length <= max;
}

const CHECKS = {
	name: (form) => fits(trimmed(form.name), NAME_MAX),
	recipe: (form) => RECIPES.some((recipe) => recipe.id === form.recipe),
	trigger_word: (form) => typeof form.trigger_word === 'string' && TRIGGER_WORD.test(form.trigger_word),
	class_word: (form) => fits(trimmed(form.class_word), CLASS_WORD_MAX) && !LINE_BREAK.test(trimmed(form.class_word)),
	consent: (form) => form.consent === true
};

export function emptyForm() {
	return { name: '', recipe: RECIPES[0].id, trigger_word: '', class_word: '', consent: false };
}

function messageOf(field, form) {
	return field === 'consent' && recipeOf(form.recipe).consent === RIGHTS_CONSENT ? RIGHTS_MESSAGE : MESSAGES[field];
}

export function formErrors(form) {
	return Object.fromEntries(Object.entries(CHECKS).filter(([, check]) => !check(form)).map(([field]) => [field, messageOf(field, form)]));
}

export function nameError(name) {
	return CHECKS.name({ name }) ? '' : MESSAGES.name;
}

export function datasetFields(form) {
	return { name: form.name, recipe: form.recipe, trigger_word: form.trigger_word, class_word: form.class_word };
}

export function recipeOf(id) {
	return RECIPES.find((recipe) => recipe.id === id) ?? RECIPES[0];
}

export function consentChange(from, to) {
	return recipeOf(from).consent === recipeOf(to).consent ? '' : recipeOf(to).consent;
}

export function recipeLabel(id) {
	return RECIPES.find((recipe) => recipe.id === id)?.label ?? id;
}
