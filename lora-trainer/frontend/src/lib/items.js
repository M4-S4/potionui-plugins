export const ACTIVE = 'active';
export const EXCLUDED = 'excluded';
export const PROSE = 'prose';

export function captionOf(item, style = PROSE) {
	return (style === PROSE ? item.caption : item.styled_captions?.[style]) ?? '';
}

export function itemCounts(items, style = PROSE) {
	const active = items.filter((item) => item.state === ACTIVE);
	return {
		total: items.length,
		active: active.length,
		excluded: items.length - active.length,
		uncaptioned: active.filter((item) => !captionOf(item, style)).length
	};
}

export function captionTypes(items, style = PROSE) {
	return items.filter((item) => item.state === ACTIVE && item.captioned_for?.[style]).map((item) => item.captioned_for[style]);
}

export function switchedState(item) {
	return item.state === ACTIVE ? EXCLUDED : ACTIVE;
}

export function replaceItem(items, changed) {
	return items.map((item) => (item.id === changed.id ? changed : item));
}

export function withoutItems(items, ids) {
	return items.filter((item) => !ids.includes(item.id));
}

export function withAdded(items, added) {
	return [...items, ...added].sort((left, right) => (left.id < right.id ? -1 : 1));
}

export function toggleSelected(selected, id) {
	return selected.includes(id) ? selected.filter((entry) => entry !== id) : [...selected, id];
}

export function keepSelected(selected, items) {
	return selected.filter((id) => items.some((item) => item.id === id));
}

export function captionChanged(item, draft, style = PROSE) {
	return draft.trim() !== captionOf(item, style);
}

export function imageLabel(position) {
	return position ? `Image ${position}` : 'An image no longer in the dataset';
}

export function idsToSwitch(items, selected, state) {
	return items.filter((item) => selected.includes(item.id) && item.state !== state).map((item) => item.id);
}
