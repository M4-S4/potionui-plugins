import { positive } from './values.js';

const EVERY_STEP = 1;

export function isPreserving(options) {
	return Number(options?.preservation) > 0;
}

export function slowdown(measured, options) {
	if (!isPreserving(options) || !Number.isFinite(measured)) return 1;
	const every = positive(options.preservation_every) ? options.preservation_every : EVERY_STEP;
	return 1 + (measured - 1) / every;
}
