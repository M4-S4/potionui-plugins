<script>
	let { title, text = '', plain = false, children } = $props();
</script>

<section class="flex flex-col gap-2.5">
	<h2 class="flex items-center gap-2.5 font-mono text-xs font-semibold uppercase tracking-wider text-fg">
		{title}
		{#if text}<span class="font-sans font-normal normal-case tracking-normal text-fg-muted">{text}</span>{/if}
		<span class="h-px flex-1 bg-line" aria-hidden="true"></span>
	</h2>
	{#if plain}{@render children()}{:else}<div class="flex flex-col gap-3 rounded-lg border border-line-strong bg-surface-2 p-3">{@render children()}</div>{/if}
</section>
