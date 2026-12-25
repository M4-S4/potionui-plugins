<script>
	import ActionButton from './ActionButton.svelte';
	import Icon from './Icon.svelte';
	import PickerMenu from './PickerMenu.svelte';
	import { companionNote } from '../lib/baseModels.js';
	import { formatBytes } from '../lib/format.js';
	import { fileGroups } from '../lib/menus.js';

	let { entry, choices, chosen, companion, onChoose } = $props();

	let anchor = $state(null);
	let open = $state(false);
	const file = $derived(choices.find(({ id }) => id === chosen) ?? null);
	const note = $derived(companion ? companionNote(chosen, choices, companion) : '');
</script>

<div class="flex flex-col gap-1">
	<span class="text-sm text-fg-muted">{entry.label}</span>
	<div class="flex items-center gap-2.5 rounded-lg border border-line-strong bg-surface-1 p-2" bind:this={anchor}>
		<span class="flex h-9 w-9 shrink-0 items-center justify-center rounded bg-surface-3 text-fg-muted"><Icon name="cube" /></span>
		<span class="flex min-w-0 flex-1 flex-col">
			<span class="truncate text-sm font-medium text-fg" title={file?.label}>{file?.label ?? 'Choose a file'}</span>
			{#if file?.bytes}<span class="font-mono text-xs text-fg-muted">{formatBytes(file.bytes)}</span>{/if}
		</span>
		<ActionButton onclick={() => (open = !open)}>{file ? 'Swap' : 'Choose'}</ActionButton>
	</div>
	{#if note}<span class="text-xs text-warning">{note}</span>{/if}
</div>
{#if open}
	<PickerMenu
		label="Choose the {entry.label}"
		placeholder="Search a file"
		empty={entry.empty}
		{anchor}
		groupsFor={(query) => fileGroups(choices, query)}
		current={chosen}
		{onChoose}
		onClose={() => (open = false)}
	/>
{/if}
