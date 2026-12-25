<script>
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';

	let { images = null, source = null, over, title, text = '', tone = 'muted', center, side = undefined } = $props();

	const TONES = { muted: 'text-fg-muted', success: 'text-fg-muted', warning: 'text-warning', danger: 'text-danger' };
</script>

<div class="lt-bar grid items-center gap-x-6 gap-y-3 border-t border-line bg-canvas px-4 py-2.5">
	<div class="flex min-w-0 items-center gap-4">
		<div class="hidden h-14 w-14 shrink-0 items-center justify-center overflow-hidden rounded bg-surface-2 text-fg-subtle sm:flex">
			{#if source}<LoadedImage {images} {source} alt="" />{:else}<Icon name="image" />{/if}
		</div>
		<div class="flex min-w-0 flex-col" role="status">
			<span class="truncate font-mono text-xs text-fg-subtle">{over}</span>
			<span class="truncate text-md font-semibold text-fg">{title}</span>
			{#if text}<span class="line-clamp-2 text-xs {TONES[tone]}" title={text}>{text}</span>{/if}
		</div>
	</div>
	<div class="flex flex-wrap items-center justify-center gap-3 lg:flex-nowrap lg:whitespace-nowrap">{@render center?.()}</div>
	{#if side}<div class="lt-bar-side flex flex-wrap items-center gap-x-8 gap-y-2">{@render side()}</div>{/if}
</div>
