<script>
	import CaptionVariants from './CaptionVariants.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { FIELD } from './field.js';
	import { stylePlaceholder } from '../lib/captions.js';
	import { ACTIVE, PROSE, captionChanged, captionOf, imageLabel } from '../lib/items.js';

	let { entry, items, thumbnails, style, onCaption, onVariants, onSwitch, onRemove } = $props();

	let draft = $state('');

	const item = $derived(items.find((candidate) => candidate.id === entry.itemId) ?? null);
	const label = $derived(imageLabel(entry.position));
	const stored = $derived(item ? captionOf(item, style) : '');
	const likenesses = $derived(
		[
			{ title: 'Looks like', partners: entry.partners },
			{ title: 'Caption close to', partners: entry.captionPartners ?? [] }
		]
			.filter(({ partners }) => partners.length)
			.map(({ title, partners }) => ({
				title,
				partners: partners.map((partner) => ({ ...partner, item: items.find((candidate) => candidate.id === partner.itemId) ?? null }))
			}))
	);

	$effect(() => {
		draft = stored;
	});

	function save() {
		if (item && captionChanged(item, draft, style)) onCaption(item, draft);
	}
</script>

<li class="flex flex-col gap-3 rounded-lg border bg-surface-1 p-3 sm:flex-row {entry.blocking.length ? 'border-danger/40' : 'border-line'}">
	{#if item}
		<Thumbnail {thumbnails} source={item.media_ref} {label} size="h-32 w-32 {item.state === ACTIVE ? '' : 'opacity-60'}" />
	{:else}
		<div class="flex h-32 w-32 shrink-0 items-center justify-center rounded bg-surface-3 p-1 text-center text-xs text-fg-subtle">{label}</div>
	{/if}
	<div class="flex min-w-0 flex-1 flex-col gap-2">
		<div class="flex flex-wrap items-center gap-2">
			<span class="text-sm font-medium text-fg">{label}</span>
			{#if item && item.state !== ACTIVE}
				<span class="rounded bg-surface-3 px-1.5 py-0.5 text-xs text-fg-muted">Excluded</span>
			{/if}
			{#if !item && entry.position}
				<span class="rounded bg-surface-3 px-1.5 py-0.5 text-xs text-fg-muted">Removed</span>
			{/if}
		</div>
		<ul class="flex flex-col gap-1 text-sm">
			{#each entry.blocking as message, index (index)}
				<li class="text-danger">{message}</li>
			{/each}
			{#each entry.warnings as message, index (index)}
				<li class="text-warning">{message}</li>
			{/each}
		</ul>
		{#each likenesses as { title, partners } (title)}
			<div class="flex flex-wrap items-center gap-2 text-xs text-fg-muted">
				<span>{title}</span>
				{#each partners as partner (partner.itemId)}
					<span class="flex items-center gap-1">
						{#if partner.item}
							<Thumbnail {thumbnails} source={partner.item.media_ref} label={imageLabel(partner.position)} size="h-12 w-12" />
						{/if}
						{imageLabel(partner.position)}
					</span>
				{/each}
			</div>
		{/each}
		{#if item}
			{#if entry.caption}
				<textarea class="{FIELD} min-h-16 resize-y" aria-label="Caption of {label}" placeholder={stylePlaceholder(style)} bind:value={draft} onblur={save}></textarea>
				{#if style === PROSE}
					<CaptionVariants {item} {label} {onVariants} />
				{/if}
			{/if}
			<div class="flex gap-3 text-xs">
				<button type="button" class="text-fg-muted hover:text-fg" onclick={() => onSwitch(item)}>{item.state === ACTIVE ? 'Exclude' : 'Include'}</button>
				<button type="button" class="text-fg-muted hover:text-danger" onclick={() => onRemove(item)}>Remove</button>
			</div>
		{/if}
	</div>
</li>
