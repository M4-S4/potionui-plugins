import { serverTime } from './format.js';

export const SHAPE_OPTIONS = ['rank', 'alpha', 'lora_kind'];

function list(value) {
	return Array.isArray(value) ? value : [];
}

function runLabel(run, format) {
	const date = serverTime(run.finished_at);
	const name = run.dataset ?? 'A removed dataset';
	return date ? `${name}, ${format(date)}` : name;
}

function stepLabel(checkpoint) {
	return checkpoint.merged ? `Merged, up to step ${checkpoint.step}` : `Step ${checkpoint.step}`;
}

export function startGroups(sources, baseModelId, format) {
	return list(sources)
		.filter((run) => run.base_model_id === baseModelId)
		.map((run) => ({
			id: run.run_id,
			label: runLabel(run, format),
			checkpoints: [...list(run.checkpoints)]
				.sort((left, right) => Boolean(left.merged) - Boolean(right.merged) || right.step - left.step)
				.map((checkpoint) => ({ id: checkpoint.id, label: stepLabel(checkpoint) }))
		}));
}

export function startOrigin(sources, baseModelId, checkpointId) {
	const run = list(sources).find((entry) => entry.base_model_id === baseModelId && list(entry.checkpoints).some(({ id }) => id === checkpointId));
	return run ? { asked: { run_id: run.run_id, checkpoint_id: checkpointId }, options: run.options } : null;
}

export function withOrigin(plan, origin) {
	return plan && origin ? { ...plan, start_from: origin.asked } : plan;
}

export function originNote(config) {
	const step = config?.lora?.init?.step;
	return Number.isInteger(step) ? `This run started from the LoRA of an earlier run, at its step ${step}.` : '';
}
