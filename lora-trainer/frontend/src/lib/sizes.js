function known(area) {
	return Number.isFinite(area) && area > 0;
}

export function pixelShare(measured, areas) {
	const trained = Array.isArray(areas) ? areas.filter(known) : [];
	if (!known(measured) || !trained.length) return 1;
	return trained.reduce((sum, area) => sum + area, 0) / trained.length / measured;
}
