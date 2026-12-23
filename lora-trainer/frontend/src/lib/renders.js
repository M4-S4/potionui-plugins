import { above, percentOf } from './values.js';

const RUNNING = 'running';
const DONE = 'done';
export const DRAW_WORDS = 'Drawing the samples';
export const REFINE_WORDS = 'Refining the score';
const DRAW_FAILED = 'The samples could not be drawn.';
const REFINE_FAILED = 'The score could not be refined.';

export function renderState(render) {
	const refine = render?.refine === true;
	const state = { live: false, text: '', failed: false, refine, progress: null };
	if (!render || render.status === DONE) return state;
	if (render.status !== RUNNING) return { ...state, text: render.message || (refine ? REFINE_FAILED : DRAW_FAILED), failed: true };
	const words = refine ? REFINE_WORDS : DRAW_WORDS;
	const { done, total } = render;
	if (!above(total) || !Number.isFinite(done)) return { ...state, live: true, text: `${words}…` };
	return { ...state, live: true, text: `${words} · image ${Math.min(done + 1, total)} of ${total}`, progress: percentOf(done / total) };
}

export function renderFinished(before, after) {
	return before?.status === RUNNING && after?.status === DONE && before.checkpoint_id === after.checkpoint_id;
}
