import { PROSE } from './items.js';
import { above, filled, list, textOf } from './values.js';

export const SINGLE_FILE_TYPE = 'checkpoint';
export const BASE_MODEL = { role: 'denoiser', type: 'diffusion_model', label: 'Base model', empty: 'None of the base models you can use can be trained here.' };
export const COMPANIONS = [
	{ role: 'text_encoder', type: 'text_encoder', label: 'Text encoder', empty: 'You can use no text encoder of the model library.' },
	{ role: 'vae', type: 'vae', label: 'VAE', empty: 'You can use no VAE of the model library.' }
];
export const MODEL_ROLES = [BASE_MODEL, ...COMPANIONS];
const BLOCKING = 'blocking';

export function modelChoices(data) {
	return list(data?.models)
		.filter((model) => filled(model?.id))
		.map((model) => ({ id: model.id, label: textOf(model.filename) || model.id, bytes: above(model.file_size) ? model.file_size : null }));
}

export function planOf(chosen, family = null, singleFile = false) {
	const roles = singleFile ? [BASE_MODEL] : MODEL_ROLES;
	if (!roles.every(({ role }) => filled(chosen[role]))) return null;
	const models = Object.fromEntries(roles.map(({ role }) => [role, chosen[role]]));
	return filled(family) ? { family, models } : { models };
}

const CAPTION_CODES = ['empty_caption', 'trigger_in_caption', 'quality_words', 'permanent_traits', 'similar_captions'];

function positionOf(items, id) {
	const index = items.findIndex((item) => item.id === id);
	return index < 0 ? null : index + 1;
}

function imageEntry(images, items, id) {
	if (!images.has(id)) images.set(id, { itemId: id, position: positionOf(items, id), blocking: [], warnings: [], partners: [], captionPartners: [], caption: false });
	return images.get(id);
}

function addPartner(partners, items, other) {
	if (!filled(other) || partners.some((partner) => partner.itemId === other)) return;
	partners.push({ itemId: other, position: positionOf(items, other) });
}

function order(left, right) {
	const weight = (image) => (image.blocking.length ? 0 : 1);
	return weight(left) - weight(right) || (left.position ?? Infinity) - (right.position ?? Infinity);
}

export function groupFindings(result, items) {
	const blocking = [];
	const warnings = [];
	const images = new Map();
	for (const finding of list(result?.findings)) {
		const severe = finding.severity === BLOCKING;
		if (!finding.item_id) {
			(severe ? blocking : warnings).push(finding.message);
			continue;
		}
		const image = imageEntry(images, items, finding.item_id);
		(severe ? image.blocking : image.warnings).push(finding.message);
		image.caption ||= CAPTION_CODES.includes(finding.code);
		addPartner(image.partners, items, finding.detail?.duplicate_of);
		addPartner(image.captionPartners, items, finding.detail?.similar_to);
	}
	const captionStyle = textOf(result?.caption_style) || PROSE;
	return { canLaunch: result?.can_launch === true, captionStyle, blocking, warnings, images: [...images.values()].sort(order) };
}
