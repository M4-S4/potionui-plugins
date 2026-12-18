export const MODEL_ROLES = [
	{ role: 'denoiser', type: 'diffusion_model', label: 'Base model', empty: 'None of the base models you can use can be trained here.' },
	{ role: 'text_encoder', type: 'text_encoder', label: 'Text encoder', empty: 'You can use no text encoder of the model library.' },
	{ role: 'vae', type: 'vae', label: 'VAE', empty: 'You can use no VAE of the model library.' }
];
const BLOCKING = 'blocking';

function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

export function modelChoices(data) {
	const models = Array.isArray(data?.models) ? data.models : [];
	return models.filter((model) => filled(model?.id)).map((model) => ({ id: model.id, label: filled(model.filename) ? model.filename : model.id }));
}

export function planOf(chosen) {
	if (!MODEL_ROLES.every(({ role }) => filled(chosen[role]))) return null;
	return { models: Object.fromEntries(MODEL_ROLES.map(({ role }) => [role, chosen[role]])) };
}

function grouped(findings, items) {
	const global = [];
	const images = [];
	for (const finding of findings) {
		if (!finding.item_id) {
			global.push(finding.message);
			continue;
		}
		let image = images.find((entry) => entry.itemId === finding.item_id);
		if (!image) {
			const index = items.findIndex((item) => item.id === finding.item_id);
			image = { itemId: finding.item_id, position: index < 0 ? null : index + 1, messages: [] };
			images.push(image);
		}
		image.messages.push(finding.message);
	}
	return { global, images };
}

export function groupFindings(result, items) {
	const findings = Array.isArray(result?.findings) ? result.findings : [];
	return {
		canLaunch: result?.can_launch === true,
		blocking: grouped(findings.filter((finding) => finding.severity === BLOCKING), items),
		warnings: grouped(findings.filter((finding) => finding.severity !== BLOCKING), items)
	};
}
