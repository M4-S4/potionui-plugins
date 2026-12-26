<script>
	let { label, children } = $props();
</script>

<aside class="lt-pane flex min-w-0 flex-col gap-3 border-line bg-surface-1 px-3 py-4" aria-label={label}>
	{@render children()}
</aside>
