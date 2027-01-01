export const FITTED = null;
const PIXELS = 1;
const MOST = 4;
const CLOSE_TO_PIXELS = 0.8;
const TWICE = 2;
const SLACK = 0.001;
const CENTRE = { x: 0, y: 0 };

export function fitScale(box, image) {
	const scale = Math.min(box.width / image.width, box.height / image.height);
	return Number.isFinite(scale) && scale > 0 ? scale : PIXELS;
}

function within(value, shown, room) {
	const most = Math.max(0, (shown - room) / 2);
	return Math.min(Math.max(value, -most), most) + 0;
}

function placed(scale, x, y, box, image) {
	return { scale, x: within(x, image.width * scale, box.width), y: within(y, image.height * scale, box.height) };
}

export function settled(view, box, image) {
	const fit = fitScale(box, image);
	if (view === FITTED) return { scale: fit, ...CENTRE, zoomed: false };
	return { ...placed(view.scale, view.x, view.y, box, image), zoomed: view.scale > fit + SLACK };
}

export function zoomTo(view, wanted, box, image, point = CENTRE) {
	const fit = fitScale(box, image);
	const scale = Math.min(Math.max(wanted, Math.min(fit, PIXELS)), Math.max(fit, MOST));
	if (Math.abs(scale - fit) < SLACK) return FITTED;
	const from = settled(view, box, image);
	const moved = (at, offset) => at - ((at - offset) * scale) / from.scale;
	return placed(scale, moved(point.x, from.x), moved(point.y, from.y), box, image);
}

export function panned(view, dx, dy, box, image) {
	return view === FITTED ? view : placed(view.scale, view.x + dx, view.y + dy, box, image);
}

export function toggled(view, box, image, point) {
	if (view !== FITTED) return FITTED;
	const fit = fitScale(box, image);
	return zoomTo(view, fit < CLOSE_TO_PIXELS ? PIXELS : fit * TWICE, box, image, point);
}

export function pointerZoom(before, after) {
	const apart = ([first, second]) => Math.hypot(first.x - second.x, first.y - second.y);
	return apart(before) ? apart(after) / apart(before) : 1;
}
