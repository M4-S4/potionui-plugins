<script>
	import LoadedImage from './LoadedImage.svelte';

	let { name, samples, caption = '' } = $props();
</script>

<li class="relative aspect-square overflow-hidden rounded-md border border-line bg-surface-3">
	<LoadedImage images={samples} source={name} alt="Sample {name}" text={name} padding="p-2 text-center" lazy={false} />
	{#if caption}
		<p class="absolute inset-x-0 bottom-0 truncate bg-surface-1 px-2 py-1 text-xs text-fg" title={caption}>{caption}</p>
	{/if}
</li>
