<script>
	import LoadedImage from './LoadedImage.svelte';
	import { ACTIVE, captionOf, imageLabel } from '../lib/items.js';

	let { item, position, thumbnails, style, opened = false, selected = false, onSelect = undefined, onOpen } = $props();

	const active = $derived(item.state === ACTIVE);
	const label = $derived(imageLabel(position));
	const caption = $derived(captionOf(item, style));
</script>

<li class="relative overflow-hidden rounded-lg border bg-surface-1 {opened ? 'border-signal ring-1 ring-signal' : selected ? 'border-accent' : 'border-line hover:border-line-hover'}">
	<button type="button" class="block w-full text-left" aria-label="Open {label}" aria-pressed={opened} onclick={() => onOpen(item.id)}>
		<span class="block aspect-square bg-surface-3 {active ? '' : 'opacity-50'}"><LoadedImage images={thumbnails} source={item.media_ref} alt={label} /></span>
		<span class="block truncate px-2.5 py-2 text-xs {caption ? 'text-fg-muted' : 'text-warning'}" title={caption}>{caption || 'No caption'}</span>
	</button>
	{#if onSelect}
		<label class="absolute left-2 top-2 flex items-center gap-1 rounded bg-scrim/70 px-1.5 py-0.5 text-xs text-scrim-on">
			<input type="checkbox" aria-label="Select {label}" checked={selected} onchange={() => onSelect(item.id)} />
			{position}
		</label>
	{/if}
	{#if !active}
		<span class="pointer-events-none absolute right-2 top-2 rounded bg-scrim/70 px-1.5 py-0.5 text-xs text-scrim-on">Excluded</span>
	{/if}
</li>
