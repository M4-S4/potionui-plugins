export const ACTIVE = 'active';
export const EXCLUDED = 'excluded';

export function itemCounts(items) {
	const active = items.filter((item) => item.state === ACTIVE);
	return {
		total: items.length,
		active: active.length,
		excluded: items.length - active.length,
		uncaptioned: active.filter((item) => !item.caption).length
	};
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

export function captionChanged(item, draft) {
	return draft.trim() !== item.caption;
}

export function imageLabel(position) {
	return position ? `Image ${position}` : 'An image no longer in the dataset';
}

export function idsToSwitch(items, selected, state) {
	return items.filter((item) => selected.includes(item.id) && item.state !== state).map((item) => item.id);
}
