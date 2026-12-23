<script>
	import CaptionVariants from './CaptionVariants.svelte';
	import LoadedImage from './LoadedImage.svelte';
	import { FIELD } from './field.js';
	import { stylePlaceholder } from '../lib/captions.js';
	import { ACTIVE, PROSE, captionChanged, captionOf, imageLabel } from '../lib/items.js';

	let { item, position, thumbnails, template, showTemplate, style, selected, onSelect, onCaption, onVariants, onSwitch, onRemove } = $props();

	let draft = $state('');

	const active = $derived(item.state === ACTIVE);
	const label = $derived(imageLabel(position));
	const stored = $derived(captionOf(item, style));

	$effect(() => {
		if (style) draft = stored;
	});

	function save() {
		if (captionChanged(item, draft, style)) onCaption(item, draft);
	}
</script>

<li class="flex flex-col overflow-hidden rounded-lg border bg-surface-1 {selected ? 'border-accent' : 'border-line'} {active ? '' : 'opacity-60'}">
	<div class="relative aspect-square bg-surface-3">
		<LoadedImage images={thumbnails} source={item.media_ref} alt={label} />
		<label class="absolute left-2 top-2 flex items-center gap-1 rounded bg-scrim/70 px-1.5 py-0.5 text-xs text-scrim-on">
			<input type="checkbox" checked={selected} onchange={() => onSelect(item)} />
			{position}
		</label>
		{#if !active}
			<span class="absolute right-2 top-2 rounded bg-scrim/70 px-1.5 py-0.5 text-xs text-scrim-on">Excluded</span>
		{/if}
	</div>
	<div class="flex flex-1 flex-col gap-2 p-2">
		{#if showTemplate}
			<span class="truncate font-mono text-xs text-fg-subtle">{template}</span>
		{/if}
		<textarea class="{FIELD} min-h-20 flex-1 resize-y" aria-label="Caption of {label}" placeholder={stylePlaceholder(style)} bind:value={draft} onblur={save}></textarea>
		{#if style === PROSE}
			<CaptionVariants {item} {label} {onVariants} />
		{/if}
		<div class="flex gap-2 text-xs">
			<button type="button" class="text-fg-muted hover:text-fg" onclick={() => onSwitch(item)}>{active ? 'Exclude' : 'Include'}</button>
			<button type="button" class="ml-auto text-fg-muted hover:text-danger" onclick={() => onRemove(item)}>Remove</button>
		</div>
	</div>
</li>
