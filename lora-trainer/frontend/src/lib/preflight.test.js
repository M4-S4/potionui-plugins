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
	assert.deepEqual(modelChoices({ models: [{ id: 'm1', filename: 'moss.safetensors' }, { id: 'm2' }, { filename: 'no-id.safetensors' }], total: 3 }), [
		{ id: 'm1', label: 'moss.safetensors' },
		{ id: 'm2', label: 'm2' }
	]);
	assert.deepEqual(modelChoices(null), []);
});

test('a plan names one model for each role, and none until all three are chosen', () => {
	assert.deepEqual(planOf({ denoiser: 'd', text_encoder: 't', vae: 'v' }), { models: { denoiser: 'd', text_encoder: 't', vae: 'v' } });
	assert.equal(planOf({ denoiser: 'd', text_encoder: '', vae: 'v' }), null);
	assert.equal(planOf({ denoiser: 'd', text_encoder: 't' }), null);
});

test('the findings split into blocking ones and warnings, each global or per image', () => {
	const items = [{ id: 'a' }, { id: 'b' }, { id: 'c' }];
	const result = {
		can_launch: false,
		findings: [
			finding('too_few_images', 'blocking'),
			finding('empty_caption', 'blocking', 'c'),
			finding('low_resolution', 'warning', 'b'),
			finding('blurry_image', 'warning', 'b'),
			finding('unreadable_image', 'blocking', 'c'),
			finding('image_embedder_missing', 'warning'),
			finding('no_face', 'warning', 'gone')
		]
	};

	assert.deepEqual(groupFindings(result, items), {
		canLaunch: false,
		blocking: {
			global: ['too_few_images message'],
			images: [{ itemId: 'c', position: 3, messages: ['empty_caption message', 'unreadable_image message'] }]
		},
		warnings: {
			global: ['image_embedder_missing message'],
			images: [
				{ itemId: 'b', position: 2, messages: ['low_resolution message', 'blurry_image message'] },
				{ itemId: 'gone', position: null, messages: ['no_face message'] }
			]
		}
	});
});

test('the first image of the dataset is image 1', () => {
	const result = { can_launch: true, findings: [finding('no_face', 'warning', 'a')] };

	assert.deepEqual(groupFindings(result, [{ id: 'a' }]).warnings.images, [{ itemId: 'a', position: 1, messages: ['no_face message'] }]);
});

test('a clean result can launch and lists nothing', () => {
	const empty = { global: [], images: [] };

	assert.deepEqual(groupFindings({ can_launch: true, findings: [] }, []), { canLaunch: true, blocking: empty, warnings: empty });
	assert.equal(groupFindings({ can_launch: 'no', findings: [] }, []).canLaunch, false);
	assert.deepEqual(groupFindings(null, []), { canLaunch: false, blocking: empty, warnings: empty });
});
