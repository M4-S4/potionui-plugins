<script>
	let { recipes, value, onchange } = $props();

	const chosen = $derived(recipes.find(({ id }) => id === value));
</script>

<div class="flex flex-col gap-1">
	<span class="text-sm text-fg-muted">Type</span>
	<div class="grid grid-cols-2 gap-1.5" role="group" aria-label="Type">
		{#each recipes as { id, label } (id)}
			<button
				type="button"
				class="rounded-md border px-2 py-1.5 text-sm transition-colors {id === value ? 'border-signal bg-signal/10 font-medium text-signal' : 'border-line-strong bg-surface-1 text-fg-muted hover:text-fg'}"
				aria-pressed={id === value}
				onclick={() => id !== value && onchange(id)}
			>
				{label}
			</button>
		{/each}
	</div>
	{#if chosen}<p class="text-xs text-fg-subtle">{chosen.advice}</p>{/if}
</div>
