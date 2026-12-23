import { formatBytes, formatDuration, profileName } from './format.js';
import { groupFindings, planOf } from './preflight.js';
import { isPreserving, slowdown, withPreservation } from './preservation.js';
import { pixelShare } from './sizes.js';

const QUALITY = 'sample_quality';
const EXTRA = 'extra_resolutions';
export const OPTION_NAMES = ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'upscale', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', QUALITY, 'samples_at_start', 'sample_side', 'sample_prompts', 'anchor_weight', 'rank_floor', 'face_weight', 'preservation', 'preservation_every', EXTRA, 'caption_dropout', 'lora_kind'];
const PROMPTS = 'sample_prompts';
const QUALITY_HELP = 'Sets how many steps draw each sample image. The training is the same.';
const LINE = '\n';
const CHOICES = ['resolution', 'scheduler', 'sample_side', 'lora_kind'];
const PREFLIGHT_FAILED = 'preflight_failed';
const NO_PRESET = 'No memory profile was measured for this file format yet';
const COMPANIONS = ['text_encoder', 'vae'];
const MIB = 1024 * 1024;
const PER_STEPS = 1000;
const MUTED = 'muted';
const WARNING = 'warning';

function isObject(value) {
	return value !== null && typeof value === 'object' && !Array.isArray(value);
}

function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

function list(value) {
	return Array.isArray(value) ? value : [];
}

function names(value) {
	return list(value).filter(filled);
}

function count(value) {
	return typeof value === 'number' && Number.isFinite(value) && value > 0;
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

function speedNote(profile) {
	const file = profile.speed_lora?.file;
	return filled(file) ? ` These samples are drawn with the speed LoRA ${file} of the server: they follow the training, but look different from a full render.` : '';
}

function measureOf(profile) {
	const measured = profile?.measured;
	if (!isObject(measured) || !count(measured.seconds_per_image) || !count(measured.side)) return { measure: null, note: '' };
	const seconds = measured.seconds_per_image;
	const side = measured.side;
	return {
		measure: { seconds, side },
		note: ` Measured on a ${measured.card_gb} GB card at ${side}x${side} pixels on ${measured.date}: about ${formatDuration(seconds)} per image.`
	};
}

function qualities(data) {
	const steps = (name) => data?.sample_profiles?.[name]?.steps;
	const offered = names(data?.choices?.[QUALITY]).filter((name) => count(steps(name)));
	const first = data?.sample_profiles?.[offered[0]];
	return offered.map((name) => {
		const profile = data.sample_profiles[name];
		const quicker = passes(profile) < passes(first) ? ` With ${steps(name)} steps instead of ${first.steps}, expect each image in about ${share(passes(profile), passes(first))} the time, with less detail. This comes from the step count, not from a measured run.` : '';
		const { measure, note } = measureOf(profile);
		return { value: name, label: `${profileName(name)} (${steps(name)} steps)`, note: `${QUALITY_HELP}${quicker}${speedNote(profile)}${note}`, measure };
	});
}

export function qualityNote(offered, chosen) {
	return offered.find((quality) => quality.value === chosen)?.note ?? '';
}

export function readBaseModels(choices, data) {
	const offered = new Map(list(data?.models).filter(isObject).map((model) => [model.model_id, model]));
	const models = choices
		.filter((choice) => offered.has(choice.id))
		.map((choice) => {
			const { memory_preset: preset, needs, family, single_file: single, refusal } = offered.get(choice.id);
			const known = isObject(needs) ? needs : null;
			const read = { ...choice, family: filled(family) ? family : null, singleFile: single === true };
			return filled(preset) ? { ...read, preset, needs: known, reason: '' } : { ...read, preset: null, needs: known, reason: filled(refusal) ? refusal : NO_PRESET };
		});
	return {
		family: filled(data?.family) ? data.family : null,
		families: list(data?.families).filter((entry) => filled(entry?.id)).map(({ id, label }) => ({ id, label: filled(label) ? label : id })),
		models,
		choices: { ...Object.fromEntries(CHOICES.map((name) => [name, list(data?.choices?.[name])])), [QUALITY]: qualities(data) },
		companions: Object.fromEntries(COMPANIONS.map((role) => [role, companionOf(data?.companions?.[role])])),
		freeVramMib: count(data?.free_vram_mib) ? data.free_vram_mib : null
	};
}

export function companionChoices(listed, companion) {
	const marked = listed.map((choice) => ({ ...choice, recommended: companion.recommended.includes(choice.id) }));
	return [...marked.filter((choice) => choice.recommended), ...marked.filter((choice) => !choice.recommended)];
}

export function choiceLabel(choice) {
	if (choice.reason) return `${choice.label} (${choice.reason})`;
	return choice.recommended ? `${choice.label} (recommended)` : choice.label;
}

export function preselected(choices) {
	return choices.find((choice) => choice.recommended)?.id ?? '';
}

export function companionNote(chosenId, choices, companion) {
	if (!companion.files.length) return '';
	const files = companion.files.join(' or ');
	if (!choices.some((choice) => choice.recommended)) return `The file recommended for this base model (${files}) is not among the models you can use.`;
	const chosen = choices.find((choice) => choice.id === chosenId);
	return chosen && !chosen.recommended ? `This is not the file recommended for this base model (${files}). Another file may not work with it.` : '';
}

function memoryLine(needs, freeMib) {
	const needed = `Graphics card: about ${formatBytes(needs.vram_mib * MIB)} of free video memory, measured on a ${needs.card_gb} GB card.`;
	if (!count(freeMib)) return { tone: MUTED, text: `${needed} The free memory of the card could not be read.` };
	const free = `${formatBytes(freeMib * MIB)} are free now`;
	if (freeMib < needs.vram_mib) return { tone: WARNING, text: `${needed} ${free}. The run first releases the models this server keeps loaded; if that is not enough, close the other programs that use the card, or the run stops at its start.` };
	return { tone: MUTED, text: `${needed} ${free}.` };
}

export function sampleSeconds(form, measure) {
	if (!isObject(form) || !measure || form.sample_side !== measure.side) return null;
	const every = form.sample_every;
	if (!Number.isInteger(every) || !Number.isInteger(form.max_steps) || every < 0) return null;
	if (every === 0) return 0;
	const renders = Math.ceil(form.max_steps / every) + (form.samples_at_start ? 1 : 0);
	return renders * prompts(String(form.sample_prompts ?? '')).length * measure.seconds;
}

const SLOWER = 'takes longer, by how much was not measured with this model';

function trainedSides(options) {
	return [options?.resolution, ...list(options?.[EXTRA])].filter(count);
}

function trainingSpan(needs, steps, options) {
	const known = count(steps);
	const share = pixelShare(needs.pixels, trainedSides(options).map((side) => side ** 2));
	const seconds = ((known ? steps : PER_STEPS) / needs.steps_per_second) * slowdown(needs.preservation_slowdown, options) * share;
	const unmeasured = isPreserving(options) && !Number.isFinite(needs.preservation_slowdown);
	return { span: formatDuration(seconds), known, unmeasured };
}

export function trainingChoices(needs, options, dataset) {
	const chosen = isPreserving(options);
	const time = (settled) => {
		if (!isObject(needs)) return '';
		const { span, known, unmeasured } = trainingSpan(needs, settled?.max_steps, settled);
		if (unmeasured) return SLOWER;
		return known ? `about ${span} of training` : `about ${span} per ${PER_STEPS} steps`;
	};
	const choice = (on, label, note) => ({ on, label, note, chosen: chosen === on, time: time(chosen === on ? options : withPreservation(options, on)) });
	return [
		choice(false, 'Shorter training', `"${dataset.class_word}" alone, without the trigger word, also brings back what you trained.`),
		choice(true, 'Only with the trigger word', `What you trained appears far less without "${dataset.trigger_word}", and the likeness was higher in our test. Measured on one person.`)
	];
}

function timeLine(needs, steps, samplesSeconds, options) {
	const chosen = trainedSides(options);
	const sides = chosen.length ? chosen : [Math.round(Math.sqrt(needs.pixels))];
	const { span, known, unmeasured } = trainingSpan(needs, steps, options);
	const amount = known ? `for ${steps} steps` : `per ${PER_STEPS} steps`;
	const slower = unmeasured ? ` Only with the trigger word ${SLOWER}.` : '';
	const training = `Training time: about ${span} ${amount} at ${sides.map((side) => `${side}x${side}`).join(' and ')} pixels.${slower}`;
	if (typeof samplesSeconds !== 'number' || !Number.isFinite(samplesSeconds) || samplesSeconds < 0) {
		return { tone: MUTED, text: `${training} Preparing the images and rendering the samples add to it.` };
	}
	const samples = samplesSeconds > 0 ? ` Samples: about ${formatDuration(samplesSeconds)} more, from a measured run.` : '';
	return { tone: MUTED, text: `${training}${samples} Preparing the images adds to it.` };
}

const BOUNDED_BY_STEPS = ['warmup_steps', 'checkpoint_every', 'sample_every'];
const AT_MOST_STEPS = 'At most the number of steps.';

export function extraSides(sides, form) {
	return list(sides).filter((side) => side !== form?.resolution);
}

export function isExtra(form, side) {
	return list(form?.[EXTRA]).includes(side);
}

export function toggleExtra(form, side, on) {
	const kept = list(form[EXTRA]).filter((chosen) => chosen !== side);
	return { ...form, [EXTRA]: on ? [...kept, side].sort((a, b) => b - a) : kept };
}

export function withResolution(form) {
	return { ...form, [EXTRA]: list(form[EXTRA]).filter((side) => side !== form.resolution) };
}

export function fitToSteps(form) {
	const steps = form.max_steps;
	if (!Number.isInteger(steps) || steps < 1) return { form, lowered: [] };
	const lowered = BOUNDED_BY_STEPS.filter((name) => Number(form[name]) > steps);
	return { form: { ...form, ...Object.fromEntries(lowered.map((name) => [name, steps])) }, lowered };
}

export function loweredNotes(lowered, form) {
	return lowered.filter((name) => Number(form[name]) === Number(form.max_steps));
}

export function boundNote(name, lowered, form) {
	if (!BOUNDED_BY_STEPS.includes(name)) return '';
	return loweredNotes(lowered, form).includes(name) ? `Lowered to ${form.max_steps}, the number of steps.` : AT_MOST_STEPS;
}

function encoderPlace(freeMib) {
	if (!Number.isInteger(freeMib)) return ' The text encoder runs on the processor.';
	return ` The text encoder runs on the graphics card when ${formatBytes(freeMib * MIB)} are free as it starts, on the processor otherwise.`;
}

export function needLines(needs, freeMib, steps, samplesSeconds = null, options = null) {
	if (!isObject(needs)) return [];
	const processor = needs.text_encoder_on_cpu ? encoderPlace(needs.text_encoder_gpu_min_free_mib) : '';
	return [memoryLine(needs, freeMib), { tone: MUTED, text: `System memory: at least ${needs.ram_gb} GB.${processor}` }, timeLine(needs, steps, samplesSeconds, options)];
}

function formOf(options) {
	if (!isObject(options)) return null;
	return Object.fromEntries(OPTION_NAMES.map((name) => [name, name === PROMPTS ? list(options[name]).join(LINE) : options[name]]));
}

function prompts(text) {
	return text.split(LINE).map((prompt) => prompt.trim()).filter(Boolean);
}

export function optionsOf(form) {
	if (!form) return {};
	return Object.fromEntries(OPTION_NAMES.map((name) => [name, name === PROMPTS ? prompts(form[name]) : form[name]]));
}

function keyOf(plan, form, items) {
	return JSON.stringify([plan?.family ?? null, plan?.models, plan?.start_from ?? null, optionsOf(form), items.map(({ id, state, caption, variants, styled_captions }) => [id, state, caption, variants ?? [], styled_captions ?? {}])]);
}

function diskOf(data) {
	const needed = formatBytes(data?.estimate?.total);
	const free = formatBytes(data?.free_bytes);
	return needed && free ? { needed, free } : null;
}

export function checked(plan, data, items = []) {
	const form = formOf(data?.options);
	return {
		form,
		key: keyOf(plan, form, items),
		canLaunch: data?.can_launch === true && form !== null,
		request: { ...(plan.family ? { family: plan.family } : {}), models: plan.models, ...(plan.start_from ? { start_from: plan.start_from } : {}), options: data?.options },
		disk: diskOf(data)
	};
}

export function isStale(check, plan, form, items = []) {
	return check !== null && check.key !== keyOf(plan, form, items);
}

export function launchReady(check, plan, form, items = []) {
	return check !== null && check.canLaunch && !isStale(check, plan, form, items);
}

export function startOf({ later, at, idleMinutes }) {
	if (!later) return null;
	const minutes = Number(idleMinutes);
	return { at: at ? new Date(at).toISOString() : null, idle_minutes: Number.isInteger(minutes) && minutes > 0 ? minutes : 0 };
}

export function launchBody(datasetId, check, start = null) {
	return { dataset_id: datasetId, ...check.request, ...(start ? { start } : {}) };
}

export function refusedFindings(error, items) {
	return error.code === PREFLIGHT_FAILED ? groupFindings({ findings: error.items }, items) : null;
}

function parsed(text) {
	try {
		return JSON.parse(text);
	} catch {
		return null;
	}
}

export function checkRecord(plan, data, check) {
	return JSON.stringify({ chosen: plan.models, family: plan.family ?? null, start_from: plan.start_from ?? null, data, key: check.key });
}

export function restoreCheck(text, items) {
	const record = parsed(text);
	if (!isObject(record) || !isObject(record.chosen)) return null;
	const models = planOf(record.chosen, record.family, Object.keys(record.chosen).length === 1);
	if (!models) return null;
	const plan = record.start_from ? { ...models, start_from: record.start_from } : models;
	const check = checked(plan, record.data, items);
	if (check.key !== record.key) return null;
	return { chosen: plan.models, family: plan.family ?? null, startFrom: record.start_from?.checkpoint_id ?? '', check, report: groupFindings(record.data, items) };
}

export function familyLabel(families, family) {
	return families.length > 1 ? (families.find((entry) => entry.id === family)?.label ?? '') : '';
}

const CHECK_PREFIX = 'lora-trainer:check:';

function quietly(action, fallback) {
	try {
		return action();
	} catch {
		return fallback;
	}
}

export const savedChecks = {
	read: (storage, datasetId) => quietly(() => storage.getItem(CHECK_PREFIX + datasetId), null),
	write: (storage, datasetId, record) => quietly(() => storage.setItem(CHECK_PREFIX + datasetId, record)),
	forget: (storage, datasetId) => quietly(() => storage.removeItem(CHECK_PREFIX + datasetId))
};
