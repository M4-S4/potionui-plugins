const EVERY_STEP = 1;

function wholeAboveZero(value) {
	return Number.isInteger(value) && value > 0;
}

export function isPreserving(options) {
	return Number(options?.preservation) > 0;
}

export function withPreservation(options, on) {
	return { ...options, preservation: on ? 1 : 0, preservation_every: EVERY_STEP };
}

export function slowdown(measured, options) {
	if (!isPreserving(options) || !Number.isFinite(measured)) return 1;
	const every = wholeAboveZero(options.preservation_every) ? options.preservation_every : EVERY_STEP;
	return 1 + (measured - 1) / every;
}
