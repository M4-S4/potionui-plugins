import { IMAGE } from './media.js';

const PICKER = 'MediaPickerModal';
const PICKER_SOURCES = ['library', 'history', 'kits'];
const CLOSE_DELAY_MS = 300;

export function toast(host, level, message) {
	host?.notifications?.toast?.(level, message);
}

export async function confirm(host, options) {
	return typeof host?.confirm === 'function' ? Boolean(await host.confirm(options)) : false;
}

export function openImagePicker(host, doc, { title, onConfirm }) {
	const picker = host?.components?.[PICKER];
	if (!picker) return false;
	const target = doc.body.appendChild(doc.createElement('div'));
	let handle = null;
	let closed = false;
	const close = () => {
		if (closed) return;
		closed = true;
		picker.update(handle, { isOpen: false });
		setTimeout(() => {
			picker.unmount(handle);
			target.remove();
		}, CLOSE_DELAY_MS);
	};
	handle = picker.mount(target, {
		isOpen: true,
		title,
		sources: PICKER_SOURCES,
		initialSource: PICKER_SOURCES[0],
		mediaType: IMAGE,
		selectableMediaTypes: [IMAGE],
		multiple: true,
		selectedKeys: [],
		onConfirm,
		onClose: close
	});
	return true;
}
