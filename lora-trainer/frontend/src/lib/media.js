import { counted, filled, idOf } from './values.js';

export const IMAGE = 'image';
const HISTORY = 'history';
const LIBRARY = 'library';
const KIT = 'kit';

export function mediaFile(id, size) {
	return `/api/media/files/${encodeURIComponent(id)}${size ? `?size=${size}` : ''}`;
}

function kitRef(kitItem) {
	if (kitItem?.kind !== IMAGE || kitItem.missing || !filled(kitItem.media_ref)) return null;
	return { kind: LIBRARY, item_id: kitItem.media_ref };
}

export function refOf(picked) {
	if (picked?.origin?.kind === KIT) return kitRef(picked.kitItem);
	if (picked?.mediaType && picked.mediaType !== IMAGE) return null;
	const origin = picked?.origin;
	if (origin?.kind === LIBRARY && filled(origin.itemId)) return { kind: LIBRARY, item_id: origin.itemId };
	const file = idOf(origin?.fileId);
	if (origin?.kind === HISTORY && filled(origin.generationId) && file) return { kind: HISTORY, generation_id: origin.generationId, file_id: file };
	return null;
}

export function refsOf(picks) {
	const refs = [];
	const seen = new Set();
	let left = 0;
	for (const picked of picks ?? []) {
		const ref = refOf(picked);
		if (!ref) {
			left += 1;
			continue;
		}
		const key = JSON.stringify(ref);
		if (seen.has(key)) continue;
		seen.add(key);
		refs.push(ref);
	}
	return { refs, left };
}

export function createThumbnails(fetchLibraryItem) {
	const library = new Map();
	function libraryImage(id) {
		if (!library.has(id)) {
			library.set(id, fetchLibraryItem(id).then((result) => result.data?.thumbnail_medium ?? result.data?.url ?? null));
		}
		return library.get(id);
	}
	return {
		source(ref) {
			if (ref?.kind === HISTORY) return Promise.resolve(mediaFile(ref.file_id, 'medium'));
			if (ref?.kind === LIBRARY) return libraryImage(ref.item_id);
			return Promise.resolve(null);
		}
	};
}

export function createSampleImages(fetchSample, urls) {
	const made = new Map();
	return {
		source(name) {
			if (!made.has(name)) made.set(name, fetchSample(name).then((result) => (result.ok ? urls.create(result.data) : null)));
			return made.get(name);
		},
		async release() {
			const pending = [...made.values()];
			made.clear();
			for (const url of await Promise.all(pending)) if (url) urls.revoke(url);
		}
	};
}

export function addedNotes(left, skipped) {
	const notes = [];
	if (left) notes.push(`${counted(left, 'picked file is not an image and was', 'picked files are not images and were')} left out`);
	if (skipped) notes.push(`${counted(skipped, 'image was', 'images were')} already in the dataset`);
	return notes;
}
