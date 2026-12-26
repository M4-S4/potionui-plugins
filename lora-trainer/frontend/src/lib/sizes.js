import { above, list } from './values.js';

export function pixelShare(measured, areas) {
	const trained = list(areas).filter(above);
	if (!above(measured) || !trained.length) return 1;
	return trained.reduce((sum, area) => sum + area, 0) / trained.length / measured;
}
