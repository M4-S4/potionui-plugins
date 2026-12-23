<script>
	let { images, source, alt, text = undefined, padding = '', lazy = true } = $props();

	let src = $state(null);

	$effect(() => {
		let current = true;
		images.source(source).then((found) => {
			if (current) src = found;
		});
		return () => {
			current = false;
		};
	});
</script>

{#if src}
	<img {src} {alt} class="h-full w-full object-cover" loading={lazy ? 'lazy' : undefined} />
{:else}
	<span class="flex h-full items-center justify-center text-xs text-fg-subtle {padding}">{text ?? alt}</span>
{/if}
