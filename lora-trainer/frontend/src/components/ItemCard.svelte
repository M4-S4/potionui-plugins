<script>
	import { FIELD } from './field.js';
	import { ACTIVE, captionChanged, imageLabel } from '../lib/items.js';
	import { canAddVariant, cleanVariants, itemVariants, variantsChanged } from '../lib/variants.js';

	let { item, position, thumbnails, template, showTemplate, selected, onSelect, onCaption, onVariants, onSwitch, onRemove } = $props();

	let src = $state(null);
	let draft = $state('');
	let variantDrafts = $state([]);

	const active = $derived(item.state === ACTIVE);
	const label = $derived(imageLabel(position));

	$effect(() => {
		draft = item.caption;
		variantDrafts = [...itemVariants(item)];
	});

	$effect(() => {
		let current = true;
		thumbnails.source(item.media_ref).then((found) => {
			if (current) src = found;
		});
		return () => {
			current = false;
		};
	});

	function save() {
		if (captionChanged(item, draft)) onCaption(item, draft);
	}

	function saveVariants() {
		if (variantsChanged(item, variantDrafts)) onVariants(item, cleanVariants(variantDrafts));
	}

	function dropVariant(place) {
		variantDrafts = variantDrafts.filter((_, index) => index !== place);
		saveVariants();
	}
</script>

<li class="flex flex-col overflow-hidden rounded-lg border bg-surface-1 {selected ? 'border-accent' : 'border-line'} {active ? '' : 'opacity-60'}">
	<div class="relative aspect-square bg-surface-3">
		{#if src}
			<img {src} alt={label} class="h-full w-full object-cover" loading="lazy" />
		{:else}
			<span class="flex h-full items-center justify-center text-xs text-fg-subtle">{label}</span>
		{/if}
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
		<textarea class="{FIELD} min-h-20 flex-1 resize-y" aria-label="Caption of {label}" placeholder="Describe the pose, framing, clothing, setting and light" bind:value={draft} onblur={save}></textarea>
		{#each variantDrafts as _, index (index)}
			<div class="flex items-start gap-1">
				<textarea class="{FIELD} min-h-12 flex-1 resize-y" aria-label="Variant {index + 1} of the caption of {label}" placeholder="The same image told in other words" bind:value={variantDrafts[index]} onblur={saveVariants}></textarea>
				<button type="button" class="text-xs text-fg-muted hover:text-danger" aria-label="Remove variant {index + 1} of the caption of {label}" onclick={() => dropVariant(index)}>Remove</button>
			</div>
		{/each}
		{#if canAddVariant(variantDrafts)}
			<button type="button" class="self-start text-xs text-fg-muted hover:text-fg" onclick={() => (variantDrafts = [...variantDrafts, ''])}>Add a caption variant</button>
		{/if}
		<div class="flex gap-2 text-xs">
			<button type="button" class="text-fg-muted hover:text-fg" onclick={() => onSwitch(item)}>{active ? 'Exclude' : 'Include'}</button>
			<button type="button" class="ml-auto text-fg-muted hover:text-danger" onclick={() => onRemove(item)}>Remove</button>
		</div>
	</div>
</li>
