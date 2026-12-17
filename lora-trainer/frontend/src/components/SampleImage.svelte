<script>
	let { name, samples } = $props();

	let src = $state(null);

	$effect(() => {
		let current = true;
		samples.source(name).then((found) => {
			if (current) src = found;
		});
		return () => {
			current = false;
		};
	});
</script>

<li class="aspect-square overflow-hidden rounded-md border border-line bg-surface-3">
	{#if src}
		<img {src} alt="Sample {name}" class="h-full w-full object-cover" />
	{:else}
		<span class="flex h-full items-center justify-center p-2 text-center text-xs text-fg-subtle">{name}</span>
	{/if}
</li>
