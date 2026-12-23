<script>
	let { title, gap = 'gap-3', extra = '', actions = undefined, element = $bindable(null), children } = $props();

	const HEADING = 'text-md font-semibold text-fg';
</script>

<section bind:this={element} class="flex flex-col rounded-lg border border-line bg-surface-1 p-4 {gap} {extra}">
	{#if actions}
		<div class="flex flex-wrap items-center gap-2">
			<h2 class="mr-auto {HEADING}">{title}</h2>
			{@render actions()}
		</div>
	{:else}
		<h2 class={HEADING}>{title}</h2>
	{/if}
	{@render children()}
</section>
