export const IMAGE_FILES = 'image/*';
const LIBRARY = 'library';
const NO_ITEM = 'The server kept no Library item for this file';
const NAMED = 3;

function itemId(data) {
	const id = data?.id;
	if (typeof id === 'string') return id;
	return Number.isFinite(id) ? String(id) : null;
}

export async function uploadFiles(send, files, { signal, onProgress } = {}) {
	const list = [...(files ?? [])];
	const refs = [];
	const failed = [];
	for (const [done, file] of list.entries()) {
		if (signal?.aborted) return { refs, failed, cancelled: true };
		const step = (percent) => onProgress?.({ done, total: list.length, percent });
		step(0);
		const result = await send(file, step, signal);
		if (signal?.aborted) return { refs, failed, cancelled: true };
		const id = result.ok ? itemId(result.data) : null;
		if (id) refs.push({ kind: LIBRARY, item_id: id });
		else failed.push({ name: file.name, message: result.ok ? NO_ITEM : result.error.message });
	}
	return { refs, failed, cancelled: false };
}

export function uploadLabel({ done, total, percent }) {
	return `Uploading ${done + 1} of ${total} · ${Math.round(percent)}%`;
}

export function failedNotes(failed) {
	const notes = failed.slice(0, NAMED).map(({ name, message }) => `${name} was not uploaded: ${message}`);
	const more = failed.length - NAMED;
	if (more > 0) notes.push(`${more} more ${more === 1 ? 'file was' : 'files were'} not uploaded`);
	return notes;
}
