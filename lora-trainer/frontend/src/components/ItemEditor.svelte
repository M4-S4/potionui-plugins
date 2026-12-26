<script>
	import ActionButton from './ActionButton.svelte';
	import Block from './Block.svelte';
	import CaptionVariants from './CaptionVariants.svelte';
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';
	import { FIELD } from './field.js';
	import { styleLabel, stylePlaceholder } from '../lib/captions.js';
	import { ACTIVE, PROSE, captionChanged, captionOf, imageLabel } from '../lib/items.js';

	let { item, position, thumbnails, template, style, onCaption, onVariants, onSwitch, onRemove, onClose } = $props();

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

<div><ActionButton onclick={onClose}><Icon name="back" size="h-3.5 w-3.5" />Dataset settings</ActionButton></div>
<div class="aspect-square w-full overflow-hidden rounded-lg border border-line bg-surface-3 {active ? '' : 'opacity-60'}">
	<LoadedImage images={thumbnails} source={item.media_ref} alt={label} fit="object-contain" />
</div>
<Block title={label} text={active ? '' : 'Excluded'}>
	<span class="text-sm text-fg-muted">{styleLabel(style)} caption</span>
	{#if template}<span class="truncate font-mono text-xs text-fg-subtle">{template}</span>{/if}
	<textarea class="{FIELD} min-h-28 resize-y" aria-label="Caption of {label}" placeholder={stylePlaceholder(style)} bind:value={draft} onblur={save}></textarea>
	{#if style === PROSE}<CaptionVariants {item} {label} {onVariants} />{/if}
</Block>
<div class="flex gap-2">
	<ActionButton onclick={() => onSwitch(item)}>{active ? 'Exclude' : 'Include'}</ActionButton>
	<ActionButton variant="danger" onclick={() => onRemove(item)}>Remove</ActionButton>
</div>
