<script>
	import ActionButton from './ActionButton.svelte';
	import Crumb from './Crumb.svelte';
	import Icon from './Icon.svelte';
	import PickerMenu from './PickerMenu.svelte';
	import { trainedOn } from '../lib/finished.js';
	import { formatBytes } from '../lib/format.js';
	import { modelGroups } from '../lib/menus.js';
	import { BASE_MODEL } from '../lib/preflight.js';
	import { counted } from '../lib/values.js';

	let { training, viewed = undefined, runs, on, onChosen, onOpenModels } = $props();

	const base = $derived(training.base);
	const shown = $derived(viewed ? trainedOn(viewed) : { family: base ? training.family || base.label : 'Choose a model', size: formatBytes(base?.bytes) });
	const amount = $derived(counted(training.models.length, 'model', 'models'));

	function choose(id) {
		training.choose(BASE_MODEL.role, id);
		onChosen();
	}
</script>

<Crumb label="Model" value={shown.family} detail={shown.size} {on}>
	{#snippet lead()}<span class="flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded bg-surface-3 text-fg-muted"><Icon name="cube" size="h-3 w-3" /></span>{/snippet}
	{#snippet menu({ anchor, close })}
		<PickerMenu
			label="Choose a model"
			placeholder="Search {amount}: name or family"
			empty={training.loadError || BASE_MODEL.empty}
			{anchor}
			groupsFor={(query) => modelGroups(training.models, training.offer.families, runs, query)}
			current={base?.id}
			onChoose={choose}
			onClose={close}
		>
			{#snippet footer()}
				<ActionButton onclick={onOpenModels}>Open Models</ActionButton>
				<span class="ml-auto font-mono">{amount}</span>
			{/snippet}
		</PickerMenu>
	{/snippet}
</Crumb>
