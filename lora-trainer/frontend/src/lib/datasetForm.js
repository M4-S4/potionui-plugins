import { filled, list, textOf } from './values.js';

const NAME_MAX = 80;
const CLASS_WORD_MAX = 40;
const TRIGGER_WORD = /^[A-Za-z0-9_-]{2,32}$/;
const LINE_BREAK = /[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/;
const MESSAGES = {
	name: `The name must have 1 to ${NAME_MAX} characters`,
	trigger_word: 'The trigger word has 2 to 32 letters, digits, underscores or hyphens',
	class_word: `The class word is a single line of 1 to ${CLASS_WORD_MAX} characters`
};

function trimmed(value) {
	return textOf(value).trim();
}

function fits(value, max) {
	const length = [...value].length;
	return length >= 1 && length <= max;
}

const CHECKS = {
	name: (form) => fits(trimmed(form.name), NAME_MAX),
	recipe: (form, recipes) => recipes.some((recipe) => recipe.id === form.recipe),
	trigger_word: (form) => typeof form.trigger_word === 'string' && TRIGGER_WORD.test(form.trigger_word),
	class_word: (form) => fits(trimmed(form.class_word), CLASS_WORD_MAX) && !LINE_BREAK.test(trimmed(form.class_word)),
	consent: (form) => form.consent === true
};

export function readRecipes(value) {
	return list(value).filter((recipe) => filled(recipe?.id) && filled(recipe.label));
}

export function emptyForm(recipes) {
	return { name: '', recipe: recipes[0]?.id ?? '', trigger_word: '', class_word: '', consent: false };
}

function messageOf(field, form, recipes) {
	if (field === 'recipe') return `The recipe must be one of ${recipes.map((recipe) => recipe.id).join(', ')}`;
	return field === 'consent' ? textOf(recipeOf(recipes, form.recipe)?.consent_missing) : MESSAGES[field];
}

export function formErrors(form, recipes) {
	return Object.fromEntries(Object.entries(CHECKS).filter(([, check]) => !check(form, recipes)).map(([field]) => [field, messageOf(field, form, recipes)]));
}

export function nameError(name) {
	return CHECKS.name({ name }) ? '' : MESSAGES.name;
}

export function datasetFields(form) {
	return { name: form.name, recipe: form.recipe, trigger_word: form.trigger_word, class_word: form.class_word };
}

export function recipeOf(recipes, id) {
	return recipes.find((recipe) => recipe.id === id) ?? recipes[0];
}

export function consentChange(recipes, from, to) {
	const [before, after] = [from, to].map((id) => textOf(recipeOf(recipes, id)?.consent));
	return before === after ? '' : after;
}

export function recipeLabel(recipes, id) {
	return recipes.find((recipe) => recipe.id === id)?.label ?? id;
}
