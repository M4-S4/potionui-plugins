<script>
	let { title = '', text = '', actions = undefined, element = $bindable(null), children } = $props();
</script>

<section bind:this={element} class="lt-stage lt-dots flex min-w-0 flex-col gap-4 bg-canvas p-4" aria-label={title || undefined}>
	{#if title}
		<div class="flex flex-wrap items-center gap-x-3 gap-y-2">
			<div class="mr-auto flex min-w-0 flex-wrap items-baseline gap-x-3">
				<h1 class="text-lg font-semibold text-fg">{title}</h1>
				{#if text}<p class="min-w-0 break-words text-sm text-fg-muted">{text}</p>{/if}
			</div>
			{#if actions}<div class="flex flex-wrap items-center gap-2">{@render actions()}</div>{/if}
		</div>
	{/if}
	{@render children()}
</section>
