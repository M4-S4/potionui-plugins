import { mount, unmount } from 'svelte';
import LoraTrainerPage from './LoraTrainerPage.svelte';

export { LoraTrainerPage as default };

export function mountPlugin(target, props) {
	return mount(LoraTrainerPage, { target, props });
}

export function unmountPlugin(instance) {
	unmount(instance);
}
