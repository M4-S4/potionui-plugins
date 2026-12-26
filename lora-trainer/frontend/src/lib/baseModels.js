import { findBaseModels, listModels } from './client.js';
import { formatBytes, formatDuration, profileName } from './format.js';
import { BASE_MODEL, COMPANIONS, MODEL_ROLES, SINGLE_FILE_TYPE, modelChoices } from './preflight.js';
import { PROSE } from './items.js';
import { QUALITY } from './runForm.js';
import { above, filled, isObject, list, textOf } from './values.js';

const QUALITY_HELP = 'Sets how many steps draw each sample image. The training is the same.';
const CHOICES = ['resolution', 'scheduler', 'sample_side', 'lora_kind'];
const NO_PRESET = 'No memory profile was measured for this file format yet';

function names(value) {
	return list(value).filter(filled);
}

function companionOf(value) {
	return { files: names(value?.files), recommended: names(value?.recommended_ids) };
}

function share(passes, most) {
	return passes * 2 === most ? 'half' : `${Math.round((passes / most) * 100)}% of`;
}

function passes(profile) {
	return profile.steps * (typeof profile.cfg === 'number' && profile.cfg <= 1 ? 1 : 2);
}

function quickerNote(profile, first) {
	if (passes(profile) >= passes(first)) return '';
	return ` With ${profile.steps} steps instead of ${first.steps}, expect each image in about ${share(passes(profile), passes(first))} the time, with less detail. This comes from the step count, not from a measured run.`;
}

function speedNote(profile) {
	const file = profile.speed_lora?.file;
	return filled(file) ? ` These samples are drawn with the speed LoRA ${file} of the server: they follow the training, but look different from a full render.` : '';
}

function measureNote(profile) {
	const measured = profile?.measured;
	if (!isObject(measured) || !above(measured.seconds_per_image) || !above(measured.side)) return '';
	const { seconds_per_image: seconds, side } = measured;
	return ` Measured on a ${measured.card_gb} GB card at ${side}x${side} pixels on ${measured.date}: about ${formatDuration(seconds)} per image.`;
}

function qualities(data) {
	const offered = names(data?.choices?.[QUALITY])
		.map((name) => ({ name, profile: data.sample_profiles?.[name] }))
		.filter(({ profile }) => above(profile?.steps));
	return offered.map(({ name, profile }) => ({
		value: name,
		label: `${profileName(name)} (${profile.steps} steps)`,
		note: `${QUALITY_HELP}${quickerNote(profile, offered[0].profile)}${speedNote(profile)}${measureNote(profile)}`
	}));
}

export function qualityNote(offered, chosen) {
	return offered.find((quality) => quality.value === chosen)?.note ?? '';
}

export function readBaseModels(choices, data) {
	const offered = new Map(list(data?.models).filter(isObject).map((model) => [model.model_id, model]));
	const models = choices
		.filter((choice) => offered.has(choice.id))
		.map((choice) => {
			const { memory_preset: preset, needs, family, single_file: single, caption_style: captionStyle, refusal, note } = offered.get(choice.id);
			return {
				...choice,
				family: textOf(family) || null,
				singleFile: single === true,
				captionStyle: textOf(captionStyle) || PROSE,
				note: textOf(note),
				preset: textOf(preset) || null,
				needs: isObject(needs) ? needs : null,
				reason: filled(preset) ? '' : textOf(refusal) || NO_PRESET
			};
		});
	return {
		family: textOf(data?.family) || null,
		families: list(data?.families).filter((entry) => filled(entry?.id)).map(({ id, label }) => ({ id, label: textOf(label) || id })),
		models,
		choices: { ...Object.fromEntries(CHOICES.map((name) => [name, list(data?.choices?.[name])])), [QUALITY]: qualities(data) },
		companions: Object.fromEntries(COMPANIONS.map(({ role }) => [role, companionOf(data?.companions?.[role])])),
		freeVramMib: above(data?.free_vram_mib) ? data.free_vram_mib : null
	};
}

export function companionChoices(listed, companion) {
	const marked = listed.map((choice) => ({ ...choice, recommended: companion.recommended.includes(choice.id) }));
	return [...marked.filter((choice) => choice.recommended), ...marked.filter((choice) => !choice.recommended)];
}

export const NO_OFFER = { ...readBaseModels([], null), files: {}, refusal: '' };

export async function listModelFiles(api, everything) {
	const types = [...MODEL_ROLES.map(({ type }) => type), SINGLE_FILE_TYPE];
	const listed = await Promise.all(types.map((type) => listModels(api, type, everything)));
	const refused = listed.find((result) => !result.ok);
	if (refused) return refused;
	const read = listed.map((result) => modelChoices(result.data));
	const files = Object.fromEntries(MODEL_ROLES.map(({ role }, index) => [role, read[index]]));
	return { ok: true, data: { ...files, [BASE_MODEL.role]: [...files[BASE_MODEL.role], ...read.at(-1)] } };
}

export async function offerModels(api, files, family) {
	const ids = (role) => files[role].map((choice) => choice.id);
	const compared = Object.fromEntries(COMPANIONS.map(({ role }) => [`${role}_ids`, ids(role)]));
	const answer = await findBaseModels(api, ids(BASE_MODEL.role), family ? { ...compared, family } : compared);
	const { models, ...offer } = readBaseModels(files[BASE_MODEL.role], answer.data);
	const companions = COMPANIONS.map(({ role }) => [role, companionChoices(files[role], offer.companions[role])]);
	return { ...offer, files: { [BASE_MODEL.role]: models, ...Object.fromEntries(companions) }, refusal: answer.error?.message ?? '' };
}

export function preselected(choices) {
	return choices.find((choice) => choice.recommended)?.id ?? '';
}

export function withCompanions(chosen, files) {
	return Object.fromEntries(COMPANIONS.map(({ role }) => [role, chosen[role] || preselected(files[role])]));
}

export function companionNote(chosenId, choices, companion) {
	if (!companion.files.length) return '';
	const files = companion.files.join(' or ');
	if (!choices.some((choice) => choice.recommended)) return `The file recommended for this base model (${files}) is not among the models you can use.`;
	const chosen = choices.find((choice) => choice.id === chosenId);
	return chosen && !chosen.recommended ? `This is not the file recommended for this base model (${files}). Another file may not work with it.` : '';
}

export function familyLabel(families, family) {
	return families.find((entry) => entry.id === family)?.label ?? '';
}

export function filesSize(base, chosen, files) {
	const others = base?.singleFile ? [] : COMPANIONS.map(({ role }) => list(files[role]).find((choice) => choice.id === chosen[role]));
	return formatBytes([base, ...others].reduce((total, choice) => total + (choice?.bytes ?? 0), 0) || null);
}
