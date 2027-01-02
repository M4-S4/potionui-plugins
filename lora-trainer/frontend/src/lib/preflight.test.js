import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MODEL_ROLES, groupFindings, modelChoices, planOf } from './preflight.js';

const finding = (code, severity, item_id = null) => ({ code, severity, message: `${code} message`, item_id, detail: {} });

test('the three base models are asked by their role, each from the models of its type', () => {
	assert.deepEqual(MODEL_ROLES, [
		{ role: 'denoiser', type: 'diffusion_model', label: 'Base model', empty: 'None of the base models you can use can be trained here.' },
		{ role: 'text_encoder', type: 'text_encoder', label: 'Text encoder', empty: 'You can use no text encoder of the model library.' },
		{ role: 'vae', type: 'vae', label: 'VAE', empty: 'You can use no VAE of the model library.' }
	]);
});

test('the models of a type become choices named by their file', () => {
	assert.deepEqual(modelChoices({ models: [{ id: 'm1', filename: 'moss.safetensors', file_size: 7 }, { id: 'm2' }, { filename: 'no-id.safetensors' }], total: 3 }), [
		{ id: 'm1', label: 'moss.safetensors', bytes: 7 },
		{ id: 'm2', label: 'm2', bytes: null }
	]);
	assert.deepEqual(modelChoices(null), []);
});

test('a plan names one model for each role, and none until all three are chosen', () => {
	assert.deepEqual(planOf({ denoiser: 'd', text_encoder: 't', vae: 'v' }), { models: { denoiser: 'd', text_encoder: 't', vae: 'v' } });
	assert.equal(planOf({ denoiser: 'd', text_encoder: '', vae: 'v' }), null);
	assert.equal(planOf({ denoiser: 'd', text_encoder: 't' }), null);
});

test('a plan of a base model in a single file names that file alone', () => {
	assert.deepEqual(planOf({ denoiser: 'd', text_encoder: 't', vae: '' }, 'sdxl', true), { family: 'sdxl', models: { denoiser: 'd' } });
	assert.equal(planOf({ denoiser: '', text_encoder: 't', vae: 'v' }, 'sdxl', true), null);
});

test('a plan names the model family when one is known', () => {
	assert.deepEqual(planOf({ denoiser: 'd', text_encoder: 't', vae: 'v' }, 'twin'), { family: 'twin', models: { denoiser: 'd', text_encoder: 't', vae: 'v' } });
	assert.deepEqual(planOf({ denoiser: 'd', text_encoder: 't', vae: 'v' }, ''), { models: { denoiser: 'd', text_encoder: 't', vae: 'v' } });
	assert.equal(planOf({ denoiser: 'd', text_encoder: '', vae: 'v' }, 'twin'), null);
});

test('the findings split into global ones and one entry per image, blocking ones first, then by position', () => {
	const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
	const result = {
		can_launch: false,
		findings: [
			finding('too_few_images', 'blocking'),
			finding('low_resolution', 'warning', 'b'),
			finding('empty_caption', 'blocking', 'c'),
			finding('blurry_image', 'warning', 'b'),
			finding('unreadable_image', 'blocking', 'c'),
			finding('image_embedder_missing', 'warning'),
			finding('no_face', 'warning', 'gone'),
			finding('no_face', 'warning', 'a')
		]
	};

	assert.deepEqual(groupFindings(result, items), {
		canLaunch: false,
		captionStyle: 'prose',
		blocking: ['too_few_images message'],
		warnings: ['image_embedder_missing message'],
		images: [
			{ itemId: 'c', position: 3, blocking: ['empty_caption message', 'unreadable_image message'], warnings: [], partners: [], captionPartners: [], caption: true },
			{ itemId: 'a', position: 1, blocking: [], warnings: ['no_face message'], partners: [], captionPartners: [], caption: false },
			{ itemId: 'b', position: 2, blocking: [], warnings: ['low_resolution message', 'blurry_image message'], partners: [], captionPartners: [], caption: false },
			{ itemId: 'gone', position: null, blocking: [], warnings: ['no_face message'], partners: [], captionPartners: [], caption: false }
		]
	});
});

test('a near duplicate names the image it looks like, once', () => {
	const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
	const twin = (item, of) => ({ ...finding('near_duplicates', 'warning', item), detail: { duplicate_of: of, cosine: 0.97 } });
	const result = { can_launch: true, findings: [twin('c', 'a'), twin('c', 'b'), twin('c', 'a'), { ...finding('near_duplicates', 'warning', 'b'), detail: null }] };

	const [second, third] = groupFindings(result, items).images;

	assert.deepEqual(third.partners, [{ itemId: 'a', position: 1 }, { itemId: 'b', position: 2 }]);
	assert.deepEqual(second.partners, []);
});

for (const code of ['trigger_in_caption', 'quality_words', 'permanent_traits']) {
	test(`the finding ${code} offers the caption to fix`, () => {
		const result = { can_launch: true, findings: [finding(code, 'warning', 'a')] };

		assert.equal(groupFindings(result, [{ id: 'a' }]).images[0].caption, true);
	});
}

test('a clean result can launch and lists nothing', () => {
	const empty = { captionStyle: 'prose', blocking: [], warnings: [], images: [] };

	assert.deepEqual(groupFindings({ can_launch: true, findings: [] }, []), { canLaunch: true, ...empty });
	assert.equal(groupFindings({ can_launch: 'no', findings: [] }, []).canLaunch, false);
	assert.deepEqual(groupFindings(null, []), { canLaunch: false, ...empty });
});

test('a caption close to another one offers the caption to fix and names the other image, apart from the lookalikes', () => {
	const items = [{ id: 'a' }, { id: 'b' }];
	const result = { can_launch: true, findings: [{ ...finding('similar_captions', 'warning', 'b'), detail: { similar_to: 'a', similarity: 0.9 } }, finding('captions_alike', 'warning')] };

	const grouped = groupFindings(result, items);

	assert.deepEqual(grouped.warnings, ['captions_alike message']);
	assert.deepEqual(grouped.images, [
		{ itemId: 'b', position: 2, blocking: [], warnings: ['similar_captions message'], partners: [], captionPartners: [{ itemId: 'a', position: 1 }], caption: true }
	]);
});

test('the caption style of the family of the run is the one its findings are fixed in', () => {
	assert.equal(groupFindings({ can_launch: true, caption_style: 'tags', findings: [] }, []).captionStyle, 'tags');
});
