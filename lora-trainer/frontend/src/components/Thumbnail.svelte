<script>
	import LoadedImage from './LoadedImage.svelte';

	let { thumbnails, source, label, size } = $props();
</script>

<div class="shrink-0 overflow-hidden rounded bg-surface-3 {size}">
	<LoadedImage images={thumbnails} {source} alt={label} padding="p-1 text-center" />
</div>
