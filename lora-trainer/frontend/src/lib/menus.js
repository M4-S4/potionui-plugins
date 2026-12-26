import { familyLabel } from './baseModels.js';
import { recipeLabel } from './datasetForm.js';
import { formatBytes } from './format.js';
import { datasetSummary } from './tabs.js';
import { counted } from './values.js';

const WARNING = 'warning';

function matches(query, texts) {
	const wanted = query.trim().toLowerCase();
	return !wanted || texts.some((text) => text?.toLowerCase().includes(wanted));
}

function filledGroups(groups) {
	return groups.filter(({ rows }) => rows.length);
}

export function datasetGroups(datasets, runs, query, recipes) {
	const types = new Set([...recipes, ...datasets.map(({ recipe }) => ({ id: recipe }))].map(({ id }) => id));
	return filledGroups(
		[...types].map((id) => ({ id, label: recipeLabel(recipes, id) })).map(({ id, label }) => ({
			label,
			rows: datasets
				.filter((dataset) => dataset.recipe === id && matches(query, [dataset.name, label, dataset.trigger_word, dataset.class_word]))
				.map((dataset) => {
					const { text, waiting } = datasetSummary(dataset, runs);
					return { id: dataset.id, title: dataset.name, text, note: waiting, tone: WARNING, dataset };
				})
		}))
	);
}

function trainings(runs, modelId) {
	const amount = runs.filter((run) => run.base_model_id === modelId).length;
	return amount ? `${counted(amount, 'training', 'trainings')} here` : 'not trained yet';
}

export function modelGroups(models, families, runs, query) {
	return filledGroups(
		[...new Set(models.map((model) => model.family))].map((family) => {
			const label = familyLabel(families, family);
			return {
				label,
				rows: models
					.filter((model) => model.family === family && matches(query, [model.label, label]))
					.map((model) => ({
						id: model.id,
						title: model.label,
						text: model.reason ? '' : trainings(runs, model.id),
						note: model.reason,
						tone: WARNING,
						aside: formatBytes(model.bytes),
						disabled: Boolean(model.reason)
					}))
			};
		})
	);
}

export function fileGroups(choices, query) {
	const rows = (recommended) =>
		choices
			.filter((choice) => Boolean(choice.recommended) === recommended && matches(query, [choice.label]))
			.map((choice) => ({ id: choice.id, title: choice.label, text: '', aside: formatBytes(choice.bytes) }));
	return filledGroups([
		{ label: 'Recommended for this model', rows: rows(true) },
		{ label: 'Other files', rows: rows(false) }
	]);
}

export function rowsOf(groups) {
	return groups.flatMap(({ rows }) => rows);
}

export function nextRow(rows, activeId, key) {
	const free = rows.filter((row) => !row.disabled);
	if (!free.length) return null;
	const place = free.findIndex((row) => row.id === activeId);
	const step = key === 'ArrowUp' ? -1 : 1;
	if (place < 0) return free.at(step > 0 ? 0 : -1).id;
	return free[(place + step + free.length) % free.length].id;
}
