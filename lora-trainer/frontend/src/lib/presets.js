import { PER_PROMPT, PROMPTS, fitToSteps, formOf, optionsOf } from './runForm.js';
import { isPreserving } from './preservation.js';
import { above, isObject, list } from './values.js';

export const RECOMMENDED = 'recommended';
export const CUSTOM = 'custom';
const CHARACTER = 'character';
const FREE = ['seed', PROMPTS, PER_PROMPT];
const HELD = ({ trigger_word: trigger }) => `Includes Trigger word only: what you trained appears far less without "${trigger}". Slower steps. Tried here on one dataset.`;
const TEXTS = {
	quick: { label: 'Quick try', note: () => 'See if the images work before a full training. Fewer steps and lighter samples: expect a weaker likeness.' },
	[RECOMMENDED]: { label: 'Recommended', note: ({ recipe }, untried) => (untried ? 'The default settings. Not tried yet with this model.' : recipe === CHARACTER ? 'The settings our tests led to for this model.' : 'Common practice for this kind of dataset. Not measured here yet.') },
	trigger_only: { label: 'Trigger word only', note: ({ trigger_word: trigger, class_word: word }) => `What you trained appears far less without "${trigger}", for example with "${word}" alone. Slower steps.` }
};

export function readPresets(data) {
	return list(data?.presets)
		.filter(({ id, options }) => TEXTS[id] && formOf(options))
		.map(({ id, options }) => ({ id, form: formOf(options) }));
}

export function readBasis(data) {
	const basis = data?.basis;
	return isObject(basis) && above(basis.images) && above(basis.reference_images) && above(basis.reference_steps) ? basis : null;
}

function stepsNote(basis, steps) {
	if (!basis || !above(steps) || steps === basis.reference_steps) return '';
	return ` Steps set for your ${basis.images} images, from ${basis.reference_steps} for ${basis.reference_images}. This adjustment follows common practice and was not measured.`;
}

export function presetForm(preset, origin) {
	return origin ? fitToSteps({ ...preset.form, ...origin.options }).form : preset.form;
}

function compared(form) {
	const options = optionsOf(form);
	return JSON.stringify(Object.entries(options).filter(([name]) => !FREE.includes(name)));
}

export function presetOf(form, presets, origin) {
	if (!form) return null;
	const wanted = compared(form);
	return presets.find((preset) => compared(presetForm(preset, origin)) === wanted)?.id ?? CUSTOM;
}

export function refreshed(form, preset, origin, before = null) {
	const kept = Object.fromEntries(FREE.map((name) => [name, form[name]]));
	const untouched = before && JSON.stringify(before[PROMPTS]) === JSON.stringify(form[PROMPTS]);
	return { ...presetForm(preset, origin), ...kept, ...(untouched ? { [PROMPTS]: preset.form[PROMPTS] } : {}) };
}

export function presetCards(presets, dataset, origin, untried = false, basis = null, form = null) {
	const shown = presets.length ? presets : Object.keys(TEXTS).map((id) => ({ id, form: null }));
	return shown.map((preset) => {
		const { label, note } = TEXTS[preset.id];
		const steps = preset.id === RECOMMENDED ? stepsNote(basis, preset.form?.max_steps) : '';
		return { id: preset.id, label, note: (preset.id === RECOMMENDED && isPreserving(preset.form) ? HELD(dataset) : note(dataset, untried)) + steps, options: preset.form && optionsOf(form ? refreshed(form, preset, origin) : presetForm(preset, origin)) };
	});
}
