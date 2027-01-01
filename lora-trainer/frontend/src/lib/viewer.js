import { resultGrid, scoreText } from './checkpoints.js';
import { sampleGroups, sampleName } from './events.js';
import { resultActions } from './runs.js';
import { list, textOf } from './values.js';

const START = 'start';
const BEFORE = 'Before training';
const UNSCORED = { score: '', margin: '', best: false, choosable: false };

function cellsOf(samples, prompts) {
	return list(samples)
		.map((sample) => ({
			name: sampleName(sample?.path),
			key: `${sample?.prompt_index}:${sample?.seed}`,
			prompt: textOf(prompts[sample?.prompt_index]),
			score: scoreText(sample?.score)
		}))
		.filter(({ name }) => name);
}

export function resultRounds(run) {
	const prompts = list(run.config?.samples?.prompts);
	const samples = new Map(list(run.checkpoints).map((checkpoint) => [checkpoint.id, checkpoint.samples]));
	const exporting = resultActions(run).export;
	const rows = resultGrid(run).rows.map(({ id, label, score, margin, best, exportable }) => ({
		id,
		label,
		score,
		margin,
		best,
		choosable: exporting && exportable,
		cells: cellsOf(samples.get(id), prompts)
	}));
	return [...rows, { ...UNSCORED, id: START, label: BEFORE, cells: cellsOf(run.start_samples, prompts) }].filter(({ cells }) => cells.length);
}

function freeCells(entries) {
	const seen = new Map();
	return entries.map(({ name, prompt }) => {
		const times = seen.get(prompt) ?? 0;
		seen.set(prompt, times + 1);
		return { name, key: `${times}:${prompt}`, prompt, score: '' };
	});
}

export function runRounds(drawn, config) {
	const prompts = list(config?.samples?.prompts);
	const indexes = new Map(drawn.map(({ name, index }) => [name, index]));
	return sampleGroups(drawn).map(({ step, names, free }) => ({
		...UNSCORED,
		id: step,
		label: step ? `Step ${step}` : BEFORE,
		cells: [...names.map((name) => ({ name, key: indexes.get(name), prompt: textOf(prompts[indexes.get(name)]), score: '' })), ...freeCells(free)]
	}));
}

export function locate(rounds, name) {
	for (const round of rounds) {
		const cell = round.cells.find((entry) => entry.name === name);
		if (cell) return { round, cell };
	}
	return null;
}

export function beside(rounds, name, delta) {
	const found = locate(rounds, name);
	if (!found) return name;
	const { cells } = found.round;
	return cells.at((cells.indexOf(found.cell) + delta) % cells.length).name;
}

export function twins(rounds, name) {
	const found = locate(rounds, name);
	if (!found) return [];
	return rounds.map((round) => ({
		round,
		name: round.cells.find(({ key }) => key === found.cell.key)?.name ?? null,
		current: round === found.round
	}));
}

export function across(rounds, name, delta) {
	const drawn = twins(rounds, name).filter((twin) => twin.name);
	return drawn[drawn.findIndex(({ current }) => current) + delta]?.name ?? name;
}

export function singleRound(label, name) {
	return [{ ...UNSCORED, id: name, label, cells: [{ name, key: name, prompt: '', score: '' }] }];
}
