export const PART = ' · ';

export function isObject(value) {
	return value !== null && typeof value === 'object' && !Array.isArray(value);
}

export function filled(value) {
	return typeof value === 'string' && value.length > 0;
}

export function above(value) {
	return Number.isFinite(value) && value > 0;
}

export function whole(value) {
	return Number.isInteger(value) && value >= 0;
}

export function positive(value) {
	return Number.isInteger(value) && value > 0;
}

export function countOf(value) {
	return positive(value) ? value : 0;
}

export function list(value) {
	return Array.isArray(value) ? value : [];
}

export function textOf(value) {
	return typeof value === 'string' ? value : '';
}

export function idOf(value) {
	if (filled(value)) return value;
	return Number.isFinite(value) ? String(value) : null;
}

export function counted(amount, one, many) {
	return `${amount} ${amount === 1 ? one : many}`;
}

export function rounded(value) {
	return Math.round(value * 100) / 100;
}

export function percentOf(share) {
	return rounded(Math.min(Math.max(share, 0), 1) * 100);
}
