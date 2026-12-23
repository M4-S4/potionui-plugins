import { test } from 'node:test';
import assert from 'node:assert/strict';
import { OPTION_NAMES, familyLabel, extraSides, isExtra, toggleExtra, withResolution, sampleSeconds, boundNote, checkRecord, fitToSteps, loweredNotes, checked, choiceLabel, companionChoices, companionNote, isStale, launchBody, launchReady, startOf, needLines, optionsOf, preselected, qualityNote, readBaseModels, refusedFindings, restoreCheck, savedChecks, trainingChoices } from './newRun.js';

const PLAN = { models: { denoiser: 'm1', text_encoder: 't1', vae: 'v1' } };
const SETTLED = {
	rank: 16,
	alpha: 16,
	learning_rate: 0.0001,
	max_steps: 2000,
	resolution: 1024,
	upscale: false,
	scheduler: 'cosine',
	warmup_steps: 100,
	seed: 4242,
	checkpoint_every: 250,
	sample_every: 250,
	sample_quality: 'faithful',
	samples_at_start: true,
	sample_side: 1024,
	sample_prompts: ['ann woman, portrait', 'ann woman, full body'],
	anchor_weight: 0,
	rank_floor: 0,
	face_weight: 1,
	preservation: 0,
	preservation_every: 1,
	extra_resolutions: [],
	caption_dropout: 0,
	lora_kind: 'lora'
};
const ANSWER = { can_launch: true, findings: [], options: SETTLED, estimate: { text_cache: 1, total: 3 * 1024 ** 3 }, free_bytes: 120 * 1024 ** 3 };
const NO_PRESET = 'No memory profile was measured for this file format yet';

test('the advanced options are the options of the server, in a fixed order', () => {
	assert.deepEqual(OPTION_NAMES, ['rank', 'alpha', 'learning_rate', 'max_steps', 'resolution', 'upscale', 'scheduler', 'warmup_steps', 'seed', 'checkpoint_every', 'sample_every', 'sample_quality', 'samples_at_start', 'sample_side', 'sample_prompts', 'anchor_weight', 'rank_floor', 'face_weight', 'preservation', 'preservation_every', 'extra_resolutions', 'caption_dropout', 'lora_kind']);
});

const PROFILES = { faithful: { steps: 50, cfg: 3, shift: 5 }, fast: { steps: 25, cfg: 3, shift: 5 } };
const QUALITY_HELP = 'Sets how many steps draw each sample image. The training is the same.';
const FAST_NOTE = 'With 25 steps instead of 50, expect each image in about half the time, with less detail. This comes from the step count, not from a measured run.';
const NEEDS = { vram_mib: 11000, ram_gb: 24, text_encoder_on_cpu: true, card_gb: 12, steps_per_second: 0.2, pixels: 1048576 };
const NOTHING = { family: null, families: [], models: [], choices: { resolution: [], scheduler: [], sample_side: [], lora_kind: [], sample_quality: [] }, companions: { text_encoder: { files: [], recommended: [] }, vae: { files: [], recommended: [] } }, freeVramMib: null };

test('base models keep the order and names of the core, only those the server offers, with their memory profile and needs', () => {
	const core = [
		{ id: 'm1', label: 'moss-int8.safetensors' },
		{ id: 'm2', label: 'other.safetensors' },
		{ id: 'm3', label: 'moss-bf16.safetensors' }
	];
	const data = {
		family: 'moss_image',
		families: [{ id: 'moss_image', label: 'MOSS-Image' }, { id: 'twin' }, { label: 'nameless' }, null],
		models: [
			{ model_id: 'm3', family: 'moss_image', format: 'bf16', memory_preset: null, needs: null },
			{ model_id: 'm1', family: 'moss_image', format: 'int8_convrot', memory_preset: 'moss-int8-12gb', needs: NEEDS }
		],
		choices: { resolution: [512, 768, 1024], scheduler: ['constant', 'cosine'], sample_side: [768, 1024], lora_kind: ['lora', 'lokr'], sample_quality: ['faithful', 'fast'] },
		sample_profiles: PROFILES,
		companions: { text_encoder: { files: ['encoder.safetensors'], recommended_ids: ['t2'] }, vae: { files: ['ae.safetensors'], recommended_ids: [] } },
		free_vram_mib: 10369
	};

	assert.deepEqual(readBaseModels(core, data), {
		family: 'moss_image',
		families: [{ id: 'moss_image', label: 'MOSS-Image' }, { id: 'twin', label: 'twin' }],
		models: [
			{ id: 'm1', label: 'moss-int8.safetensors', family: 'moss_image', singleFile: false, preset: 'moss-int8-12gb', needs: NEEDS, reason: '' },
			{ id: 'm3', label: 'moss-bf16.safetensors', family: 'moss_image', singleFile: false, preset: null, needs: null, reason: NO_PRESET }
		],
		choices: {
			resolution: [512, 768, 1024],
			scheduler: ['constant', 'cosine'],
			sample_side: [768, 1024],
			lora_kind: ['lora', 'lokr'],
			sample_quality: [
				{ value: 'faithful', label: 'Faithful (50 steps)', note: QUALITY_HELP, measure: null },
				{ value: 'fast', label: 'Fast (25 steps)', note: `${QUALITY_HELP} ${FAST_NOTE}`, measure: null }
			]
		},
		companions: { text_encoder: { files: ['encoder.safetensors'], recommended: ['t2'] }, vae: { files: ['ae.safetensors'], recommended: [] } },
		freeVramMib: 10369
	});
});

function qualities(names, profiles) {
	return readBaseModels([], { choices: { sample_quality: names }, sample_profiles: profiles }).choices.sample_quality;
}

test('a sample quality is named after its profile with its steps, in the order of the server, and compared to the first one only', () => {
	const found = qualities(['very_fast', 'faithful'], { faithful: { steps: 50 }, very_fast: { steps: 8 } });

	assert.deepEqual(found.map(({ value, label }) => [value, label]), [['very_fast', 'Very fast (8 steps)'], ['faithful', 'Faithful (50 steps)']]);
	assert.deepEqual(found.map(({ note }) => note), [QUALITY_HELP, QUALITY_HELP]);
});

test('a quality with fewer steps than the first one says which share of the time to expect, and that it is not a measurement', () => {
	const [first, half, fifth, same, more] = qualities(['faithful', 'fast', 'draft', 'twin', 'fine'], {
		faithful: { steps: 50 },
		fast: { steps: 25 },
		draft: { steps: 10 },
		twin: { steps: 50 },
		fine: { steps: 80 }
	});

	assert.equal(first.note, QUALITY_HELP);
	assert.equal(half.note, `${QUALITY_HELP} ${FAST_NOTE}`);
	assert.equal(fifth.note, `${QUALITY_HELP} With 10 steps instead of 50, expect each image in about 20% of the time, with less detail. This comes from the step count, not from a measured run.`);
	assert.equal(same.note, QUALITY_HELP);
	assert.equal(more.note, QUALITY_HELP);
});

test('a quality drawn without guidance counts one pass per step and one drawn with a speed LoRA says so', () => {
	const [, turbo] = qualities(['faithful', 'turbo'], {
		faithful: { steps: 50, cfg: 3 },
		turbo: { steps: 8, cfg: 1, speed_lora: { file: 'turbo.safetensors', sha256: 'a', strength: 1 } }
	});

	assert.equal(turbo.label, 'Turbo (8 steps)');
	assert.equal(
		turbo.note,
		`${QUALITY_HELP} With 8 steps instead of 50, expect each image in about 8% of the time, with less detail. This comes from the step count, not from a measured run. These samples are drawn with the speed LoRA turbo.safetensors of the server: they follow the training, but look different from a full render.`
	);
});

test('a quality whose steps cannot be read is not offered', () => {
	assert.deepEqual(qualities(['faithful', 'fast', 'lost', 7], { faithful: { steps: 50 }, fast: { steps: '25' }, lost: null }).map(({ value }) => value), ['faithful']);
	assert.deepEqual(qualities(['faithful'], null), []);
	assert.deepEqual(qualities('faithful', PROFILES), []);
});

const MEASURED = { seconds_per_image: 149, date: '2026-12-18', card_gb: 12, side: 1024 };
const MEASURED_NOTE = 'Measured on a 12 GB card at 1024x1024 pixels on 2026-12-18: about 2 min 29 s per image.';

test('a measured quality says its time per image with the card, the size and the date of the measure', () => {
	const [faithful, fast] = qualities(['faithful', 'fast'], { ...PROFILES, faithful: { ...PROFILES.faithful, measured: MEASURED } });

	assert.equal(faithful.note, `${QUALITY_HELP} ${MEASURED_NOTE}`);
	assert.deepEqual(faithful.measure, { seconds: 149, side: 1024 });
	assert.equal(fast.note, `${QUALITY_HELP} ${FAST_NOTE}`);
	assert.equal(fast.measure, null);
	assert.equal(qualities(['faithful'], { faithful: { steps: 50, measured: { ...MEASURED, seconds_per_image: 0 } } })[0].measure, null);
});

const FORM = { max_steps: 1800, sample_every: 300, samples_at_start: true, resolution: 768, sample_side: 1024, sample_prompts: 'a\n\n b \n' };
const MEASURE = { seconds: 149, side: 1024 };

test('the time of the samples is renders times prompts times the measured seconds, only at the measured sample size, whatever the training resolution', () => {
	assert.equal(sampleSeconds(FORM, MEASURE), 7 * 2 * 149);
	assert.equal(sampleSeconds({ ...FORM, samples_at_start: false }, MEASURE), 6 * 2 * 149);
	assert.equal(sampleSeconds({ ...FORM, max_steps: 1801 }, MEASURE), 8 * 2 * 149);
	assert.equal(sampleSeconds({ ...FORM, sample_every: 0 }, MEASURE), 0);
	assert.equal(sampleSeconds({ ...FORM, sample_side: 768, resolution: 1024 }, MEASURE), null);
	assert.equal(sampleSeconds(FORM, null), null);
	assert.equal(sampleSeconds({ ...FORM, sample_every: '300' }, MEASURE), null);
	assert.equal(sampleSeconds(null, MEASURE), null);
});

test('a known sample time joins the training time line and drops the samples from what adds to it', () => {
	assert.equal(needLines(NEEDS, 12000, 2000, 2086)[2].text, 'Training time: about 2 h 46 min for 2000 steps at 1024x1024 pixels. Samples: about 34 min 46 s more, from a measured run. Preparing the images adds to it.');
	assert.equal(needLines(NEEDS, 12000, 2000, 0)[2].text, 'Training time: about 2 h 46 min for 2000 steps at 1024x1024 pixels. Preparing the images adds to it.');
	assert.equal(needLines(NEEDS, 12000, 2000, null)[2].text, needLines(NEEDS, 12000, 2000)[2].text);
});

test('the note under the sample quality is that of the chosen one, nothing while none is chosen', () => {
	const found = qualities(['faithful', 'fast'], PROFILES);

	assert.equal(qualityNote(found, 'fast'), `${QUALITY_HELP} ${FAST_NOTE}`);
	assert.equal(qualityNote(found, 'faithful'), QUALITY_HELP);
	assert.equal(qualityNote(found, undefined), '');
	assert.equal(qualityNote(found, 'turbo'), '');
});

test('a base model answer that cannot be read offers nothing', () => {
	const core = [{ id: 'm1', label: 'm1' }];

	assert.deepEqual(readBaseModels(core, null), NOTHING);
	assert.deepEqual(
		readBaseModels(core, { models: 'm1', choices: { resolution: '1024', scheduler: null }, companions: { text_encoder: { files: 'x', recommended_ids: 't1' }, vae: null }, free_vram_mib: '9000' }),
		NOTHING
	);
	assert.deepEqual(readBaseModels(core, { companions: { vae: { files: ['ae.safetensors', 3, ''], recommended_ids: [null, 'v1'] } } }).companions.vae, { files: ['ae.safetensors'], recommended: ['v1'] });
	assert.deepEqual(readBaseModels(core, { models: [null, { model_id: 'm1', memory_preset: '', needs: 'big' }] }).models, [{ id: 'm1', label: 'm1', family: null, singleFile: false, preset: null, needs: null, reason: NO_PRESET }]);
});

test('the recommended encoders come first, in the order of the core, and are marked', () => {
	const listed = [
		{ id: 't1', label: 'a.safetensors' },
		{ id: 't2', label: 'b.safetensors' },
		{ id: 't3', label: 'c.safetensors' }
	];
	const choices = companionChoices(listed, { files: ['c.safetensors', 'b.safetensors'], recommended: ['t3', 't2'] });

	assert.deepEqual(choices, [
		{ id: 't2', label: 'b.safetensors', recommended: true },
		{ id: 't3', label: 'c.safetensors', recommended: true },
		{ id: 't1', label: 'a.safetensors', recommended: false }
	]);
	assert.deepEqual(choices.map(choiceLabel), ['b.safetensors (recommended)', 'c.safetensors (recommended)', 'a.safetensors']);
	assert.equal(choiceLabel({ label: 'moss-bf16.safetensors', reason: NO_PRESET }), `moss-bf16.safetensors (${NO_PRESET})`);
});

test('the first recommended file is chosen for the user, none when no file is recommended', () => {
	const listed = [{ id: 't1', label: 'a' }, { id: 't2', label: 'b' }, { id: 't3', label: 'c' }];

	assert.equal(preselected(companionChoices(listed, { files: ['c', 'b'], recommended: ['t3', 't2'] })), 't2');
	assert.equal(preselected(companionChoices(listed, { files: ['z'], recommended: [] })), '');
	assert.equal(preselected([]), '');
});

test('a note says which file is recommended when the chosen one is not, or when none is in the library', () => {
	const choices = companionChoices([{ id: 't1', label: 'a' }, { id: 't2', label: 'b' }], { files: ['b'], recommended: ['t2'] });
	const missing = companionChoices([{ id: 't1', label: 'a' }], { files: ['b', 'c'], recommended: [] });
	const unknown = { files: [], recommended: [] };

	assert.equal(companionNote('t2', choices, { files: ['b'] }), '');
	assert.equal(companionNote('', choices, { files: ['b'] }), '');
	assert.equal(companionNote('t1', choices, { files: ['b'] }), 'This is not the file recommended for this base model (b). Another file may not work with it.');
	assert.equal(companionNote('', missing, { files: ['b', 'c'] }), 'The file recommended for this base model (b or c) is not among the models you can use.');
	assert.equal(companionNote('t1', missing, { files: ['b', 'c'] }), 'The file recommended for this base model (b or c) is not among the models you can use.');
	assert.equal(companionNote('t1', companionChoices([{ id: 't1', label: 'a' }], unknown), unknown), '');
});

test('the needs of a base model name the free video memory, the system memory and the training time', () => {
	assert.deepEqual(needLines(NEEDS, 12000, 2000), [
		{ tone: 'muted', text: 'Graphics card: about 10.7 GB of free video memory, measured on a 12 GB card. 11.7 GB are free now.' },
		{ tone: 'muted', text: 'System memory: at least 24 GB. The text encoder runs on the processor.' },
		{ tone: 'muted', text: 'Training time: about 2 h 46 min for 2000 steps at 1024x1024 pixels. Preparing the images and rendering the samples add to it.' }
	]);
});

test('the training time grows with the preservation, by the share of the steps that do it', () => {
	const needs = { ...NEEDS, preservation_slowdown: 2.5 };
	const time = (options) => needLines(needs, 12000, 1800, 0, options)[2].text;

	assert.match(time({ preservation: 1, preservation_every: 1 }), /about 6 h 15 min for 1800 steps/);
	assert.match(time({ preservation: 1, preservation_every: 3 }), /about 3 h 45 min for 1800 steps/);
	assert.match(time({ preservation: 0, preservation_every: 1 }), /about 2 h 30 min for 1800 steps/);
	assert.equal(time(null), time({ preservation: 0 }));
});

test('the training time follows the pixels of the sizes trained and names them', () => {
	const time = (options) => needLines(NEEDS, 12000, 1800, 0, options)[2].text;

	assert.match(time({ resolution: 1024, extra_resolutions: [] }), /about 2 h 30 min for 1800 steps at 1024x1024 pixels\./);
	assert.match(time({ resolution: 1024, extra_resolutions: [768] }), /about 1 h 57 min for 1800 steps at 1024x1024 and 768x768 pixels\./);
	assert.match(time({ resolution: 768, extra_resolutions: [] }), /about 1 h 24 min for 1800 steps at 768x768 pixels\./);
	assert.match(time({ preservation: 0 }), /about 2 h 30 min for 1800 steps at 1024x1024 pixels\./);
});

test('the two kinds of training name the words of the dataset and the time each one takes', () => {
	const needs = { ...NEEDS, preservation_slowdown: 2.5 };
	const dataset = { trigger_word: 'kzeya', class_word: 'woman' };
	const [short, strict] = trainingChoices(needs, { max_steps: 1800, preservation: 0, preservation_every: 1 }, dataset);

	assert.deepEqual([short.on, short.chosen, short.time], [false, true, 'about 2 h 30 min of training']);
	assert.deepEqual([strict.on, strict.chosen, strict.time], [true, false, 'about 6 h 15 min of training']);
	assert.match(short.note, /"woman" alone/);
	assert.match(strict.note, /"kzeya"/);

	const tuned = trainingChoices(needs, { max_steps: 1800, preservation: 2, preservation_every: 3 }, dataset);
	assert.deepEqual(tuned.map(({ chosen, time }) => [chosen, time]), [[false, 'about 2 h 30 min of training'], [true, 'about 3 h 45 min of training']]);
});

test('a base model whose preservation was not timed says so instead of giving the time of a shorter training', () => {
	const needs = { ...NEEDS, preservation_slowdown: null };
	const dataset = { trigger_word: 'kzeya', class_word: 'woman' };
	const [short, strict] = trainingChoices(needs, { max_steps: 1800, preservation: 0 }, dataset);

	assert.equal(short.time, 'about 2 h 30 min of training');
	assert.match(strict.time, /takes longer/);
	assert.match(needLines(needs, 12000, 1800, 0, { preservation: 1 })[2].text, /takes longer/);
	assert.doesNotMatch(needLines(needs, 12000, 1800, 0, { preservation: 0 })[2].text, /takes longer/);
});

test('the kinds of training give no total before the steps are known and no time before a base model is chosen', () => {
	const dataset = { trigger_word: 'kzeya', class_word: 'woman' };

	assert.deepEqual(trainingChoices({ ...NEEDS, preservation_slowdown: 2 }, {}, dataset).map(({ chosen, time }) => [chosen, time]), [
		[true, 'about 1 h 23 min per 1000 steps'],
		[false, 'about 2 h 46 min per 1000 steps']
	]);
	assert.deepEqual(trainingChoices(null, { preservation: 1 }, dataset).map(({ chosen, time }) => [chosen, time]), [[false, ''], [true, '']]);
});

test('the text encoder line names the free video memory that sends it to the card when the base model has one', () => {
	const [, system] = needLines({ ...NEEDS, text_encoder_gpu_min_free_mib: 9500 }, 12000, 2000);

	assert.deepEqual(system, {
		tone: 'muted',
		text: 'System memory: at least 24 GB. The text encoder runs on the graphics card when 9.3 GB are free as it starts, on the processor otherwise.'
	});
});

test('too little free video memory is a warning, and an unread card or step count is said plainly', () => {
	const [memory, system, time] = needLines({ ...NEEDS, text_encoder_on_cpu: false }, 10369, null);

	assert.deepEqual(memory, {
		tone: 'warning',
		text: 'Graphics card: about 10.7 GB of free video memory, measured on a 12 GB card. 10.1 GB are free now. The run first releases the models this server keeps loaded; if that is not enough, close the other programs that use the card, or the run stops at its start.'
	});
	assert.equal(system.text, 'System memory: at least 24 GB.');
	assert.equal(time.text, 'Training time: about 1 h 23 min per 1000 steps at 1024x1024 pixels. Preparing the images and rendering the samples add to it.');
	assert.equal(needLines(NEEDS, undefined, 1000)[0].text, needLines(NEEDS, null, 1000)[0].text);
	assert.equal(needLines(NEEDS, null, 1000)[0].text, 'Graphics card: about 10.7 GB of free video memory, measured on a 12 GB card. The free memory of the card could not be read.');
	assert.equal(needLines(NEEDS, 11000, 1000)[0].tone, 'muted');
	assert.equal(needLines(NEEDS, 10999, 1000)[0].tone, 'warning');
	assert.equal(needLines(NEEDS, 12000, 0)[2].text, needLines(NEEDS, 12000, null)[2].text);
	assert.deepEqual(needLines(null, 12000, 1000), []);
});

test('before any check no option is sent, so the server settles every one', () => {
	assert.deepEqual(optionsOf(null), {});
});

test('a check loads the settled options into the form, prompts one per line', () => {
	const check = checked(PLAN, ANSWER);

	assert.deepEqual(check.form, { ...SETTLED, sample_prompts: 'ann woman, portrait\nann woman, full body' });
	assert.equal(check.canLaunch, true);
	assert.deepEqual(check.disk, { needed: '3.0 GB', free: '120.0 GB' });
});

test('the form sends its options in the order of the server, prompts trimmed and without blank lines', () => {
	const form = { ...checked(PLAN, ANSWER).form, rank: 32, sample_prompts: '  ann woman, smiling \n\n \nann woman, outdoors' };

	assert.deepEqual(optionsOf(form), { ...SETTLED, rank: 32, sample_prompts: ['ann woman, smiling', 'ann woman, outdoors'] });
	assert.deepEqual(Object.keys(optionsOf(form)), OPTION_NAMES);
});

test('launching sends the dataset, the models and the options exactly as the server settled them', () => {
	const check = checked(PLAN, { ...ANSWER, options: { ...SETTLED, sample_prompts: [' ann woman '] } });

	assert.deepEqual(launchBody('d1', check), { dataset_id: 'd1', models: PLAN.models, options: { ...SETTLED, sample_prompts: [' ann woman '] } });
});

test('launch is ready only after a check that can launch, while nothing changed', () => {
	const check = checked(PLAN, ANSWER);

	assert.equal(launchReady(check, PLAN, check.form), true);
	assert.equal(isStale(check, PLAN, check.form), false);
	assert.equal(launchReady(null, PLAN, check.form), false);
	assert.equal(launchReady(checked(PLAN, { ...ANSWER, can_launch: 'yes' }), PLAN, check.form), false);
	assert.equal(launchReady(check, null, check.form), false);
});

test('changing a model or an option after a check makes it stale', () => {
	const check = checked(PLAN, ANSWER);
	const otherVae = { models: { ...PLAN.models, vae: 'v2' } };

	for (const [plan, form] of [
		[otherVae, check.form],
		[PLAN, { ...check.form, seed: 1 }],
		[PLAN, { ...check.form, sample_quality: 'fast' }],
		[PLAN, { ...check.form, sample_prompts: 'ann woman, portrait' }],
		[null, check.form]
	]) {
		assert.equal(isStale(check, plan, form), true);
		assert.equal(launchReady(check, plan, form), false);
	}
	assert.equal(isStale(null, PLAN, check.form), false);
});

test('excluding, removing, recaptioning or changing the variants of an image after a check makes it stale', () => {
	const items = [
		{ id: 'a', state: 'active', caption: 'ann woman' },
		{ id: 'b', state: 'active', caption: '' }
	];
	const check = checked(PLAN, ANSWER, items);

	assert.equal(launchReady(check, PLAN, check.form, items), true);
	assert.equal(launchReady(check, PLAN, check.form, items.map((item) => ({ ...item }))), true);
	assert.equal(launchReady(check, PLAN, check.form, items.map((item) => ({ ...item, variants: [], styled_captions: {} }))), true);
	assert.equal(launchReady(check, PLAN, check.form, [items[0], { ...items[1], styled_captions: { tags: 'smile' } }]), false);
	for (const changed of [
		[items[0], { ...items[1], state: 'excluded' }],
		[items[0]],
		[items[0], { ...items[1], caption: 'ann woman, smiling' }],
		[items[0], { ...items[1], variants: ['ann woman, seated'] }]
	]) {
		assert.equal(isStale(check, PLAN, check.form, changed), true);
		assert.equal(launchReady(check, PLAN, check.form, changed), false);
	}
});

test('a check answer without options or without an estimate cannot launch and shows no disk figures', () => {
	const blocked = checked(PLAN, { can_launch: false, findings: [], options: SETTLED, estimate: null, free_bytes: null });
	const broken = checked(PLAN, { can_launch: true, findings: [], options: null, estimate: ANSWER.estimate, free_bytes: ANSWER.free_bytes });

	assert.equal(blocked.disk, null);
	assert.equal(broken.form, null);
	assert.equal(broken.canLaunch, false);
	assert.equal(checked(PLAN, { ...ANSWER, free_bytes: '1' }).disk, null);
	assert.equal(checked(PLAN, { ...ANSWER, options: [] }).form, null);
	assert.deepEqual(optionsOf(checked(PLAN, { ...ANSWER, options: { rank: 4 } }).form).sample_prompts, []);
});

test('a launch refused by the checks shows the blocking findings it lists, any other refusal none', () => {
	const items = [{ id: 'a' }, { id: 'b' }];
	const blocking = [
		{ code: 'too_few_images', severity: 'blocking', message: 'Add images', item_id: null },
		{ code: 'empty_caption', severity: 'blocking', message: 'Write a caption', item_id: 'b' }
	];

	assert.deepEqual(refusedFindings({ code: 'preflight_failed', message: 'See the findings.', status: 400, items: blocking }, items), {
		canLaunch: false,
		captionStyle: 'prose',
		blocking: ['Add images'],
		warnings: [],
		images: [{ itemId: 'b', position: 2, blocking: ['Write a caption'], warnings: [], partners: [], captionPartners: [], caption: true }]
	});
	assert.equal(refusedFindings({ code: 'invalid_option', message: 'rank: a whole number from 1 to 128', status: 400, items: ['rank'] }, items), null);
	assert.deepEqual(refusedFindings({ code: 'preflight_failed', message: 'x', status: 400 }, items).images, []);
});

test('a saved check comes back on the same dataset, models and options, with its findings', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const data = { ...ANSWER, findings: [{ code: 'no_face', severity: 'warning', message: 'No face', item_id: 'a', detail: {} }] };
	const saved = checkRecord(PLAN, data, checked(PLAN, data, items));
	const restored = restoreCheck(saved, items);

	assert.deepEqual(restored.chosen, PLAN.models);
	assert.deepEqual(restored.check, checked(PLAN, data, items));
	assert.equal(launchReady(restored.check, PLAN, restored.check.form, items), true);
	assert.deepEqual(restored.report.images.map((image) => [image.itemId, image.position]), [['a', 1]]);
});

test('a check of a plan with a model family sends the family, goes stale when the family changes and comes back with it', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const twin = { family: 'twin', models: PLAN.models };
	const check = checked(twin, ANSWER, items);
	const restored = restoreCheck(checkRecord(twin, ANSWER, check), items);

	assert.equal(launchBody('d1', check).family, 'twin');
	assert.equal(isStale(check, { ...twin, family: 'moss_image' }, check.form, items), true);
	assert.equal(isStale(check, twin, check.form, items), false);
	assert.equal(restored.family, 'twin');
	assert.equal(launchReady(restored.check, twin, restored.check.form, items), true);
	assert.equal(restoreCheck(checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER, items)), items).family, null);
	assert.equal('family' in launchBody('d1', checked(PLAN, ANSWER)), false);
});

test('a check of a base model in a single file comes back with that file alone', () => {
	const whole = { family: 'sdxl', models: { denoiser: 'm1' } };
	const restored = restoreCheck(checkRecord(whole, ANSWER, checked(whole, ANSWER)), []);

	assert.deepEqual(restored.chosen, { denoiser: 'm1' });
	assert.equal(launchReady(restored.check, whole, restored.check.form), true);
});

test('a base model the card is too small for gives the reason of the server', () => {
	const read = readBaseModels([{ id: 'm1', label: 'a' }], { models: [{ model_id: 'm1', memory_preset: null, refusal: 'The card is too small.' }] });

	assert.deepEqual([read.models[0].preset, read.models[0].reason], [null, 'The card is too small.']);
});

test('a base model says whether a single file holds it all', () => {
	const read = readBaseModels([{ id: 'm1', label: 'a' }, { id: 'm2', label: 'b' }], { models: [{ model_id: 'm1', single_file: true }, { model_id: 'm2' }] });

	assert.deepEqual(read.models.map((model) => model.singleFile), [true, false]);
});

test('a check of a run started from a LoRA sends it, goes stale when it changes and comes back with it', () => {
	const from = (id) => ({ ...PLAN, start_from: { run_id: 'r1', checkpoint_id: id } });
	const check = checked(from('c1'), ANSWER);
	const restored = restoreCheck(checkRecord(from('c1'), ANSWER, check), []);

	assert.deepEqual(launchBody('d1', check).start_from, { run_id: 'r1', checkpoint_id: 'c1' });
	assert.equal(isStale(check, from('c2'), check.form), true);
	assert.equal(isStale(check, PLAN, check.form), true);
	assert.equal(isStale(check, from('c1'), check.form), false);
	assert.equal(restored.startFrom, 'c1');
	assert.equal(launchReady(restored.check, from('c1'), restored.check.form), true);
	assert.equal(restoreCheck(checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER)), []).startFrom, '');
	assert.equal('start_from' in launchBody('d1', checked(PLAN, ANSWER)), false);
});

test('the family of the base model is named only when the server trains more than one', () => {
	const families = [{ id: 'moss_image', label: 'MOSS-Image' }, { id: 'twin', label: 'Twin' }];

	assert.equal(familyLabel(families, 'twin'), 'Twin');
	assert.equal(familyLabel(families, 'other'), '');
	assert.equal(familyLabel(families.slice(0, 1), 'moss_image'), '');
});

test('a saved check is dropped once an image, a caption or the check itself changed, or when it cannot be read', () => {
	const items = [{ id: 'a', state: 'active', caption: 'ann woman' }];
	const saved = checkRecord(PLAN, ANSWER, checked(PLAN, ANSWER, items));
	const record = JSON.parse(saved);

	assert.equal(restoreCheck(saved, [{ ...items[0], caption: 'ann woman, smiling' }]), null);
	assert.equal(restoreCheck(saved, []), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, data: { ...ANSWER, options: { ...SETTLED, seed: 1 } } }), items), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, chosen: { ...PLAN.models, vae: '' } }), items), null);
	assert.equal(restoreCheck(JSON.stringify({ ...record, data: null }), items), null);
	for (const text of [null, '', '{', '[]', 'null', JSON.stringify({ ...record, chosen: 'm1' })]) assert.equal(restoreCheck(text, items), null);
});

test('the saved check of a dataset is kept under its own name, and a storage that refuses is ignored', () => {
	const kept = new Map();
	const storage = { getItem: (name) => kept.get(name) ?? null, setItem: (name, value) => kept.set(name, value), removeItem: (name) => kept.delete(name) };
	const refusing = { getItem: () => { throw new Error('denied'); }, setItem: () => { throw new Error('full'); }, removeItem: () => { throw new Error('denied'); } };

	savedChecks.write(storage, 'd1', 'record');
	assert.deepEqual([...kept], [['lora-trainer:check:d1', 'record']]);
	assert.equal(savedChecks.read(storage, 'd1'), 'record');
	assert.equal(savedChecks.read(storage, 'd2'), null);
	savedChecks.forget(storage, 'd1');
	assert.equal(kept.size, 0);
	assert.equal(savedChecks.read(refusing, 'd1'), null);
	assert.doesNotThrow(() => savedChecks.write(refusing, 'd1', 'record'));
	assert.doesNotThrow(() => savedChecks.forget(refusing, 'd1'));
	assert.equal(savedChecks.read(undefined, 'd1'), null);
});

test('steps below a period bring that period down to the steps and say which ones, a lower or empty one stays', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 100, checkpoint_every: 250, sample_every: 60 };

	assert.deepEqual(fitToSteps(form), { form: { ...form, warmup_steps: 60, checkpoint_every: 60 }, lowered: ['warmup_steps', 'checkpoint_every'] });
	const off = { ...SETTLED, max_steps: 60, warmup_steps: 0, checkpoint_every: 20, sample_every: 0 };
	assert.deepEqual(fitToSteps(off), { form: off, lowered: [] });
	for (const steps of [null, 0, 2.5, -4]) {
		const unread = { ...SETTLED, max_steps: steps, checkpoint_every: 250 };
		assert.deepEqual(fitToSteps(unread), { form: unread, lowered: [] });
	}
});

test('a lowered note stays only while the field still holds the step count', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 60, checkpoint_every: 20, sample_every: 60 };
	assert.deepEqual(loweredNotes(['warmup_steps', 'checkpoint_every', 'sample_every'], form), ['warmup_steps', 'sample_every']);
	assert.deepEqual(loweredNotes(['sample_every'], { ...form, sample_every: '60' }), ['sample_every']);
	assert.deepEqual(loweredNotes(['sample_every'], { ...form, max_steps: 80 }), []);
	assert.deepEqual(loweredNotes([], form), []);
});

test('the fields bounded by the step count always have a note line, so lowering one does not move the form', () => {
	const form = { ...SETTLED, max_steps: 60, warmup_steps: 60, checkpoint_every: 20, sample_every: 60 };
	const lowered = ['warmup_steps', 'checkpoint_every', 'sample_every', 'seed'];

	assert.equal(boundNote('warmup_steps', lowered, form), 'Lowered to 60, the number of steps.');
	assert.equal(boundNote('sample_every', lowered, form), 'Lowered to 60, the number of steps.');
	assert.equal(boundNote('checkpoint_every', lowered, form), 'At most the number of steps.');
	assert.equal(boundNote('sample_every', [], form), 'At most the number of steps.');
	for (const name of ['seed', 'max_steps', 'rank']) assert.equal(boundNote(name, lowered, { ...form, seed: 60, rank: 60 }), '', name);
});

test('the extra training sizes offered leave out the chosen resolution', () => {
	assert.deepEqual(extraSides([512, 768, 1024], { resolution: 1024 }), [512, 768]);
	assert.deepEqual(extraSides(undefined, { resolution: 1024 }), []);
});

test('ticking an extra size adds it largest first, unticking removes it, and a form without the list reads as empty', () => {
	const form = { resolution: 1024, extra_resolutions: [512] };
	assert.deepEqual(toggleExtra(form, 768, true).extra_resolutions, [768, 512]);
	assert.deepEqual(toggleExtra(form, 512, false).extra_resolutions, []);
	assert.deepEqual(toggleExtra({ resolution: 1024 }, 768, true).extra_resolutions, [768]);
	assert.equal(isExtra(form, 512), true);
	assert.equal(isExtra({}, 512), false);
	assert.deepEqual(form.extra_resolutions, [512]);
});

test('choosing a resolution that was ticked as an extra size drops it from the extras', () => {
	assert.deepEqual(withResolution({ resolution: 768, extra_resolutions: [768, 512] }).extra_resolutions, [512]);
	assert.deepEqual(withResolution({ resolution: 768 }).extra_resolutions, []);
});

test('a launch later sends the earliest time in UTC and the free-card wait, a launch now sends no start', () => {
	const check = { request: { models: PLAN.models, options: {} } };
	const local = '2026-12-21T02:30';

	assert.equal(startOf({ later: false, at: local, idleMinutes: 15 }), null);
	assert.deepEqual(startOf({ later: true, at: local, idleMinutes: 15 }), { at: new Date(local).toISOString(), idle_minutes: 15 });
	assert.deepEqual(startOf({ later: true, at: '', idleMinutes: 30 }), { at: null, idle_minutes: 30 });
	assert.deepEqual(startOf({ later: true, at: '', idleMinutes: '' }), { at: null, idle_minutes: 0 });
	assert.deepEqual(launchBody('d1', check, { at: null, idle_minutes: 30 }), { dataset_id: 'd1', models: PLAN.models, options: {}, start: { at: null, idle_minutes: 30 } });
	assert.equal('start' in launchBody('d1', check, null), false);
});
