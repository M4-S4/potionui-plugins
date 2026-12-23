import { ask, fail } from './browser.js';
import { removeItem, setCaption, setItemState, setVariants } from './client.js';
import { replaceItem, switchedState, withoutItems } from './items.js';

export function createItemEditor({ api, read, write, style }) {
	async function changed(request) {
		const result = await request;
		if (result.ok) write(replaceItem(read(), result.data));
		else fail(result.error);
		return result.ok;
	}

	const setState = (id, state) => changed(setItemState(api(), id, state));

	return {
		setState,
		caption: (item, text) => changed(setCaption(api(), item.id, text, style())),
		vary: (item, texts) => changed(setVariants(api(), item.id, texts)),
		switchState: (item) => setState(item.id, switchedState(item)),
		async remove(ids, message) {
			if (!(await ask({ title: 'Remove images', message, variant: 'danger', confirmLabel: 'Remove' }))) return;
			const removed = [];
			for (const id of ids) {
				const result = await removeItem(api(), id);
				if (!result.ok) {
					fail(result.error);
					break;
				}
				removed.push(id);
			}
			write(withoutItems(read(), removed));
		}
	};
}
