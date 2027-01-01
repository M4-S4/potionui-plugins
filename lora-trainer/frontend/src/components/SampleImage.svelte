<script>
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';

	let { name, samples, caption = '', onOpen } = $props();
</script>

<li class="relative aspect-square overflow-hidden rounded-md border border-line bg-surface-3">
	<button type="button" class="lt-open group block h-full w-full cursor-zoom-in" aria-label="Enlarge {caption || name}" onclick={() => onOpen(name)}>
		<LoadedImage images={samples} source={name} alt="Sample {name}" text={name} padding="p-2 text-center" lazy={false} />
		<span class="lt-open-mark absolute right-1.5 top-1.5 rounded bg-scrim/70 p-1 text-scrim-on group-hover:opacity-100 group-focus-visible:opacity-100"><Icon name="zoom" /></span>
	</button>
	{#if caption}
		<p class="pointer-events-none absolute inset-x-0 bottom-0 truncate bg-surface-1 px-2 py-1 text-xs text-fg" title={caption}>{caption}</p>
	{/if}
</li>
