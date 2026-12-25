import { test } from 'node:test';
import assert from 'node:assert/strict';
import { companionChoices, companionNote, familyLabel, filesSize, listModelFiles, offerModels, preselected, qualityNote, readBaseModels, withCompanions } from './baseModels.js';

const NO_PRESET = 'No memory profile was measured for this file format yet';
const PROFILES = { faithful: { steps: 50, cfg: 3, shift: 5 }, fast: { steps: 25, cfg: 3, shift: 5 } };
const QUALITY_HELP = 'Sets how many steps draw each sample image. The training is the same.';
const FAST_NOTE = 'With 25 steps instead of 50, expect each image in about half the time, with less detail. This comes from the step count, not from a measured run.';
const NEEDS = { vram_mib: 11000, ram_gb: 24, text_encoder_on_cpu: true, card_gb: 12, steps_per_second: 0.2, pixels: 1048576 };
const NOTHING = { family: null, families: [], models: [], choices: { resolution: [], scheduler: [], sample_side: [], lora_kind: [], sample_quality: [] }, companions: { text_encoder: { files: [], recommended: [] }, vae: { files: [], recommended: [] } }, freeVramMib: null };
function qualities(names, profiles) {
	return readBaseModels([], { choices: { sample_quality: names }, sample_profiles: profiles }).choices.sample_quality;
}
const MEASURED = { seconds_per_image: 149, date: '2026-12-18', card_gb: 12, side: 1024 };
const MEASURED_NOTE = 'Measured on a 12 GB card at 1024x1024 pixels on 2026-12-18: about 2 min 29 s per image.';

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
			{ model_id: 'm3', family: 'moss_image', format: 'bf16', caption_style: 'tags', memory_preset: null, needs: null },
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
			{ id: 'm1', label: 'moss-int8.safetensors', family: 'moss_image', singleFile: false, captionStyle: 'prose', note: '', preset: 'moss-int8-12gb', needs: NEEDS, reason: '' },
			{ id: 'm3', label: 'moss-bf16.safetensors', family: 'moss_image', singleFile: false, captionStyle: 'tags', note: '', preset: null, needs: null, reason: NO_PRESET }
		],
		choices: {
			resolution: [512, 768, 1024],
			scheduler: ['constant', 'cosine'],
			sample_side: [768, 1024],
			lora_kind: ['lora', 'lokr'],
			sample_quality: [
				{ value: 'faithful', label: 'Faithful (50 steps)', note: QUALITY_HELP },
				{ value: 'fast', label: 'Fast (25 steps)', note: `${QUALITY_HELP} ${FAST_NOTE}` }
			]
		},
		companions: { text_encoder: { files: ['encoder.safetensors'], recommended: ['t2'] }, vae: { files: ['ae.safetensors'], recommended: [] } },
		freeVramMib: 10369
	});
});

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

test('a measured quality says its time per image with the card, the size and the date of the measure', () => {
	const [faithful, fast] = qualities(['faithful', 'fast'], { ...PROFILES, faithful: { ...PROFILES.faithful, measured: MEASURED } });

	assert.equal(faithful.note, `${QUALITY_HELP} ${MEASURED_NOTE}`);
	assert.equal(fast.note, `${QUALITY_HELP} ${FAST_NOTE}`);
	assert.equal(qualities(['faithful'], { faithful: { steps: 50, measured: { ...MEASURED, seconds_per_image: 0 } } })[0].note, QUALITY_HELP);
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
	assert.deepEqual(readBaseModels(core, { models: [null, { model_id: 'm1', memory_preset: '', needs: 'big' }] }).models, [{ id: 'm1', label: 'm1', family: null, singleFile: false, captionStyle: 'prose', note: '', preset: null, needs: null, reason: NO_PRESET }]);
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

test('a base model the card is too small for gives the reason of the server', () => {
	const read = readBaseModels([{ id: 'm1', label: 'a' }], { models: [{ model_id: 'm1', memory_preset: null, refusal: 'The card is too small.' }] });

	assert.deepEqual([read.models[0].preset, read.models[0].reason], [null, 'The card is too small.']);
});

test('a base model keeps the note of the server about it', () => {
	const read = readBaseModels([{ id: 'm1', label: 'a' }, { id: 'm2', label: 'b' }], { models: [{ model_id: 'm1', note: 'Never trained yet.' }, { model_id: 'm2', note: null }] });

	assert.deepEqual(read.models.map((model) => model.note), ['Never trained yet.', '']);
});

test('a base model says whether a single file holds it all', () => {
	const read = readBaseModels([{ id: 'm1', label: 'a' }, { id: 'm2', label: 'b' }], { models: [{ model_id: 'm1', single_file: true }, { model_id: 'm2' }] });

	assert.deepEqual(read.models.map((model) => model.singleFile), [true, false]);
});

test('the family of the base model is named, and an unknown one has no name', () => {
	const families = [{ id: 'moss_image', label: 'MOSS-Image' }, { id: 'twin', label: 'Twin' }];

	assert.equal(familyLabel(families, 'twin'), 'Twin');
	assert.equal(familyLabel(families, 'other'), '');
	assert.equal(familyLabel(families.slice(0, 1), 'moss_image'), 'MOSS-Image');
});

const FILES = { diffusion_model: ['m1', 'm2'], text_encoder: ['t1', 't2'], vae: ['v1'], checkpoint: ['w1'] };

function library(answers = {}) {
	const asked = [];
	const reply = (body, status = 200) => ({ ok: status === 200, status, json: async () => body });
	return {
		asked,
		fetchRawFromApp: async (path) => {
			const type = new URL(path, 'http://app').searchParams.get('model_type');
			if (answers[type]) return reply({ detail: answers[type] }, 403);
			return reply({ success: true, data: { models: FILES[type].map((id) => ({ id, filename: `${id}.safetensors` })) } });
		},
		fetchRaw: async (path, init) => {
			asked.push([path, JSON.parse(init.body)]);
			return answers.refusal ? reply({ detail: { message: answers.refusal } }, 500) : reply({ success: true, data: answers.offer });
		}
	};
}

test('the files of the library are listed by role, single files among the base models', async () => {
	const { ok, data } = await listModelFiles(library(), true);

	assert.equal(ok, true);
	assert.deepEqual(Object.entries(data).map(([role, files]) => [role, files.map(({ id }) => id)]), [['denoiser', ['m1', 'm2', 'w1']], ['text_encoder', ['t1', 't2']], ['vae', ['v1']]]);
	const refused = await listModelFiles(library({ vae: 'Not for you' }), false);
	assert.deepEqual([refused.ok, refused.error.message], [false, 'Not for you']);
});

test('the server is asked which files go together, for the family asked, and the recommended ones come first', async () => {
	const api = library({ offer: { family: 'twin', models: [{ model_id: 'w1', memory_preset: 'p', single_file: true }], companions: { text_encoder: { files: ['t2'], recommended_ids: ['t2'] } } } });
	const { data: files } = await listModelFiles(api, false);
	const offer = await offerModels(api, files, 'twin');
	await offerModels(api, files, null);

	const compared = { model_ids: ['m1', 'm2', 'w1'], text_encoder_ids: ['t1', 't2'], vae_ids: ['v1'] };
	assert.deepEqual(api.asked, [['/base-models', { ...compared, family: 'twin' }], ['/base-models', compared]]);
	assert.deepEqual([offer.family, offer.refusal], ['twin', '']);
	assert.deepEqual(offer.files.denoiser.map(({ id, preset }) => [id, preset]), [['w1', 'p']]);
	assert.deepEqual(offer.files.text_encoder.map(({ id, recommended }) => [id, recommended]), [['t2', true], ['t1', false]]);
});

test('a refused comparison offers no base model, keeps the companions of the library and says why', async () => {
	const api = library({ refusal: 'Unreadable' });
	const { data: files } = await listModelFiles(api, false);
	const offer = await offerModels(api, files, null);

	assert.equal(offer.refusal, 'Unreadable');
	assert.deepEqual([offer.files.denoiser, offer.files.vae.map(({ id }) => id)], [[], ['v1']]);
});

test('an empty companion takes the recommended file, a chosen one stays, and a list without a recommended file leaves it empty', () => {
	const files = { text_encoder: [{ id: 't1', recommended: false }, { id: 't2', recommended: true }], vae: [{ id: 'v1', recommended: true }] };

	assert.deepEqual(withCompanions({ text_encoder: '', vae: '' }, files), { text_encoder: 't2', vae: 'v1' });
	assert.deepEqual(withCompanions({ text_encoder: 't1', vae: '' }, files), { text_encoder: 't1', vae: 'v1' });
	assert.deepEqual(withCompanions({}, { text_encoder: [{ id: 't1', recommended: false }], vae: [] }), { text_encoder: '', vae: '' });
});

test('the size of the files adds the encoder and the VAE, and a single file counts alone', () => {
	const gigabyte = 1024 ** 3;
	const files = { text_encoder: [{ id: 't', bytes: 2 * gigabyte }], vae: [{ id: 'v', bytes: gigabyte }] };
	const chosen = { text_encoder: 't', vae: 'v' };

	assert.equal(filesSize({ bytes: 9 * gigabyte }, chosen, files), '12.0 GB');
	assert.equal(filesSize({ bytes: 9 * gigabyte, singleFile: true }, chosen, files), '9.0 GB');
	assert.equal(filesSize({ bytes: null, singleFile: true }, chosen, files), '');
});
