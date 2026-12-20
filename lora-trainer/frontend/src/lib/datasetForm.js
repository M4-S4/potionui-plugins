export const RECIPES = [{ id: 'character', label: 'Character' }];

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

function trimmed(value) {
	return typeof value === 'string' ? value.trim() : '';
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

export function formErrors(form) {
	return Object.fromEntries(Object.entries(CHECKS).filter(([, check]) => !check(form)).map(([field]) => [field, MESSAGES[field]]));
}

export function nameError(name) {
	return CHECKS.name({ name }) ? '' : MESSAGES.name;
}

export function datasetFields(form) {
	return { name: form.name, recipe: form.recipe, trigger_word: form.trigger_word, class_word: form.class_word };
}

export function recipeLabel(id) {
	return RECIPES.find((recipe) => recipe.id === id)?.label ?? id;
}
