import { trainedOn } from './finished.js';
import { PART, counted, list, positive } from './values.js';

const SAME_SHARE = 1;

function sides({ area, extra_areas: extra } = {}) {
	return [area, ...list(extra)].filter(positive).map((pixels) => Math.round(Math.sqrt(pixels)));
}

function samplesText({ every_steps: every, prompts } = {}) {
	return every ? `${counted(list(prompts).length, 'image', 'images')} every ${every} steps` : 'none';
}

export function runFacts(run) {
	const config = run?.config;
	if (!config) return [];
	const { file, size } = trainedOn(run);
	const { rank, alpha, kind = 'lora' } = config.lora ?? {};
	const { preservation, preservation_every: every = SAME_SHARE, ema_decay: decay } = config.training ?? {};
	return [
		['Model', [file, size].filter(Boolean).join(PART)],
		['Steps', `${config.training?.max_steps} at ${sides(config.buckets).join(' and ')} px`],
		['Sample images', samplesText(config.samples)],
		['Expert', `${kind === 'lora' ? 'LoRA' : 'LoKr'}, rank ${rank}, alpha ${alpha}, rate ${config.optimizer?.lr}`],
		['Seed', String(config.seed)],
		...(preservation ? [['Preservation', every === SAME_SHARE ? `weight ${preservation}` : `weight ${preservation}, every ${every} steps`]] : []),
		...(decay ? [['Weight averaging', String(decay)]] : [])
	];
}
