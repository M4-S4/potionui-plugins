<script>
	let { thumbnails, source, label, size } = $props();

	let src = $state(null);

	$effect(() => {
		let current = true;
		thumbnails.source(source).then((found) => {
			if (current) src = found;
		});
		return () => {
			current = false;
		};
	});
</script>

<div class="shrink-0 overflow-hidden rounded bg-surface-3 {size}">
	{#if src}
		<img {src} alt={label} class="h-full w-full object-cover" loading="lazy" />
	{:else}
		<span class="flex h-full items-center justify-center p-1 text-center text-xs text-fg-subtle">{label}</span>
	{/if}
</div>
