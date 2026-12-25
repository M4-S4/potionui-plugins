<script>
	import LoadedImage from './LoadedImage.svelte';

	let { found, thumbnails, live } = $props();
</script>

<div class="flex items-baseline gap-2">
	<h2 class="text-md font-semibold text-fg">Images learned</h2>
	{#if live && found.step}<span class="ml-auto text-sm text-fg-muted">Lit: step {found.step}</span>{/if}
</div>
<ul class="lt-learning grid gap-1.5">
	{#each found.images as image (image.file)}
		{@const lit = live && image.learning}
		<li class="lt-glow relative aspect-square overflow-hidden rounded border {lit ? 'border-signal ring-2 ring-signal' : 'border-line opacity-50'}" title="Learned {image.times} times">
			{#if image.mediaRef}<LoadedImage images={thumbnails} source={image.mediaRef} alt={image.file} text="" />{/if}
			<span class="absolute bottom-0 right-0 rounded-tl bg-scrim/70 px-1 font-mono text-[10px] text-scrim-on">{image.times}</span>
		</li>
	{/each}
</ul>
