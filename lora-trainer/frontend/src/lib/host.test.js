import { test } from 'node:test';
import assert from 'node:assert/strict';
import { confirm, openImagePicker, toast } from './host.js';

function fakeDocument() {
	const children = [];
	return {
		children,
		createElement: (tag) => ({ tag, remove() { children.splice(children.indexOf(this), 1); } }),
		body: { appendChild: (node) => (children.push(node), node) }
	};
}

function fakePicker() {
	const log = [];
	return {
		log,
		mount: (target, props) => (log.push(['mount', target, props]), { id: 'handle' }),
		update: (handle, props) => log.push(['update', handle, props]),
		unmount: (handle) => log.push(['unmount', handle])
	};
}

test('a toast goes to the notifications of the host, and is dropped without them', () => {
	const shown = [];
	toast({ notifications: { toast: (level, message) => shown.push([level, message]) } }, 'error', 'Nope');
	toast({}, 'error', 'lost');
	toast(undefined, 'error', 'lost');

	assert.deepEqual(shown, [['error', 'Nope']]);
});

test('a confirmation is the answer of the dialog of the host, and a refusal without one', async () => {
	const asked = [];
	const host = { confirm: async (options) => (asked.push(options), 1) };

	assert.equal(await confirm(host, { message: 'Delete?' }), true);
	assert.deepEqual(asked, [{ message: 'Delete?' }]);
	assert.equal(await confirm({ confirm: async () => undefined }, { message: 'x' }), false);
	assert.equal(await confirm({}, { message: 'x' }), false);
});

test('the image picker opens on every source of the host in multi-select, images only', () => {
	const picker = fakePicker();
	const doc = fakeDocument();
	const onConfirm = () => {};

	assert.equal(openImagePicker({ components: { MediaPickerModal: picker } }, doc, { title: 'Add images', onConfirm }), true);

	const [[verb, target, props]] = picker.log;
	assert.equal(verb, 'mount');
	assert.deepEqual(doc.children, [target]);
	assert.equal(props.onConfirm, onConfirm);
	assert.deepEqual({ ...props, onConfirm: undefined, onClose: undefined }, {
		isOpen: true,
		title: 'Add images',
		sources: ['library', 'history', 'kits'],
		initialSource: 'library',
		mediaType: 'image',
		selectableMediaTypes: ['image'],
		multiple: true,
		selectedKeys: [],
		onConfirm: undefined,
		onClose: undefined
	});
});

test('closing the picker hides it, then unmounts it and removes its element once', (context) => {
	context.mock.timers.enable({ apis: ['setTimeout'] });
	const picker = fakePicker();
	const doc = fakeDocument();
	openImagePicker({ components: { MediaPickerModal: picker } }, doc, { title: 'Add images', onConfirm: () => {} });
	const close = picker.log[0][2].onClose;

	close();
	close();
	assert.deepEqual(picker.log.slice(1), [['update', { id: 'handle' }, { isOpen: false }]]);
	assert.equal(doc.children.length, 1);

	context.mock.timers.tick(300);
	assert.deepEqual(picker.log.slice(2), [['unmount', { id: 'handle' }]]);
	assert.deepEqual(doc.children, []);
});

test('without the picker of the host nothing opens', () => {
	const doc = fakeDocument();

	assert.equal(openImagePicker({ components: {} }, doc, { title: 'Add images', onConfirm: () => {} }), false);
	assert.equal(openImagePicker(undefined, doc, { title: 'Add images', onConfirm: () => {} }), false);
	assert.deepEqual(doc.children, []);
});
