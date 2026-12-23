import { fitToSteps, formOf, optionsOf } from './newRun.js';

export const RECOMMENDED = 'recommended';
export const CUSTOM = 'custom';
const CHARACTER = 'character';
const FREE = ['seed', 'sample_prompts'];
const TEXTS = {
	quick: { label: 'Quick try', note: () => 'See if the images work before a full training. Fewer steps and lighter samples: expect a weaker likeness.' },
	[RECOMMENDED]: { label: 'Recommended', note: ({ recipe }, untried) => (untried ? 'The default settings. Not tried yet with this model.' : recipe === CHARACTER ? 'The settings our tests led to for this model.' : 'The default settings. Not measured yet for this kind of dataset.') },
	trigger_only: { label: 'Trigger word only', note: ({ trigger_word: trigger, class_word: word }) => `What you trained appears far less without "${trigger}", for example with "${word}" alone. Slower steps.` }
};

export function readPresets(data) {
	const listed = Array.isArray(data?.presets) ? data.presets : [];
	return listed.filter(({ id, options }) => TEXTS[id] && formOf(options)).map(({ id, options }) => ({ id, form: formOf(options) }));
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

export function presetCards(presets, dataset, origin, untried = false) {
	const shown = presets.length ? presets : Object.keys(TEXTS).map((id) => ({ id, form: null }));
	return shown.map((preset) => {
		const { label, note } = TEXTS[preset.id];
		return { id: preset.id, label, note: note(dataset, untried), options: preset.form && optionsOf(presetForm(preset, origin)) };
	});
}
