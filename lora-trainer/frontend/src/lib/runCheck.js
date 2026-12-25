import { formatBytes } from './format.js';
import { groupFindings, planOf } from './preflight.js';
import { formOf, optionsOf } from './runForm.js';
import { storedText } from './storage.js';
import { countOf, counted, isObject } from './values.js';

const PREFLIGHT_FAILED = 'preflight_failed';

function keyOf(plan, form, items) {
	return JSON.stringify([plan?.family ?? null, plan?.models, plan?.start_from ?? null, optionsOf(form), items.map(({ id, state, caption, variants, styled_captions, captioned_for }) => [id, state, caption, variants ?? [], styled_captions ?? {}, captioned_for ?? {}])]);
}

function diskOf(data) {
	const needed = formatBytes(data?.estimate?.total);
	const free = formatBytes(data?.free_bytes);
	return needed && free ? { needed, free } : null;
}

export function checked(plan, data, items = []) {
	const form = formOf(data?.options);
	return {
		form,
		key: keyOf(plan, form, items),
		canLaunch: data?.can_launch === true && form !== null,
		request: { ...(plan.family ? { family: plan.family } : {}), models: plan.models, ...(plan.start_from ? { start_from: plan.start_from } : {}), options: data?.options },
		disk: diskOf(data)
	};
}

export function isStale(check, plan, form, items = []) {
	return check !== null && check.key !== keyOf(plan, form, items);
}

export function launchReady(check, plan, form, items = []) {
	return check !== null && check.canLaunch && !isStale(check, plan, form, items);
}

export function verdictOf({ refusal, stale, report, flagged, kept }) {
	if (refusal) return { tone: 'danger', text: refusal };
	if (stale) return { tone: 'warning', text: 'Something changed since the last check. Launch checks again.' };
	if (!report) return null;
	if (!report.canLaunch) return { tone: 'danger', text: 'The run cannot start yet. See what to fix on the page.' };
	if (flagged) return { tone: 'warning', text: 'The run can start, but the check found something to look at on the page.' };
	return { tone: 'success', text: kept ? 'Your last check found nothing, and nothing changed since.' : 'The check found nothing to fix.' };
}

export function startOf({ later, at, idleMinutes }) {
	if (!later) return null;
	return { at: at ? new Date(at).toISOString() : null, idle_minutes: countOf(Number(idleMinutes)) };
}

export function launchBody(datasetId, check, start = null) {
	return { dataset_id: datasetId, ...check.request, ...(start ? { start } : {}) };
}

export function refusedFindings(error, items) {
	return error.code === PREFLIGHT_FAILED ? groupFindings({ findings: error.items }, items) : null;
}

function parsed(text) {
	try {
		return JSON.parse(text);
	} catch {
		return null;
	}
}

export function checkRecord(plan, data, check) {
	return JSON.stringify({ chosen: plan.models, family: plan.family ?? null, start_from: plan.start_from ?? null, data, key: check.key });
}

export function restoreCheck(text, items) {
	const record = parsed(text);
	if (!isObject(record) || !isObject(record.chosen)) return null;
	const models = planOf(record.chosen, record.family, Object.keys(record.chosen).length === 1);
	if (!models) return null;
	const plan = record.start_from ? { ...models, start_from: record.start_from } : models;
	const check = checked(plan, record.data, items);
	if (check.key !== record.key) return null;
	return { chosen: plan.models, family: plan.family ?? null, startFrom: record.start_from?.checkpoint_id ?? '', check, report: groupFindings(record.data, items) };
}

export const savedChecks = storedText('lora-trainer:check:');

const TITLES = { success: 'Ready to train', warning: 'Look before you launch', danger: 'The run cannot start yet' };

export function launchStatus({ busy, verdict, counts, base }) {
	if (busy) return { title: busy, text: '', tone: 'muted' };
	if (verdict) return { title: TITLES[verdict.tone], text: verdict.text, tone: verdict.tone };
	if (!counts.active) return { title: 'Not ready yet', text: counts.total ? 'Every image is excluded' : 'This dataset has no image', tone: 'muted' };
	if (counts.uncaptioned) return { title: 'Not ready yet', text: `${counted(counts.uncaptioned, 'image has', 'images have')} no caption`, tone: 'muted' };
	if (!base) return { title: 'Choose a model', text: 'The Model menu lists the ones you can train on', tone: 'muted' };
	return { title: 'Ready to train', text: 'Every image has a caption', tone: 'muted' };
}
