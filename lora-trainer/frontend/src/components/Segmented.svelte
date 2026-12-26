<script>
	let { label, options, value, disabled = false, onchange } = $props();
</script>

<div class="flex flex-col gap-1">
	<span class="text-sm text-fg-muted">{label}</span>
	<div class="flex overflow-hidden rounded-md border border-line-strong bg-surface-1" role="group" aria-label={label}>
		{#each options as option (option.id)}
			<button
				type="button"
				class="flex-1 border-l border-line-strong px-2 py-1.5 text-sm transition-colors first:border-l-0 disabled:cursor-not-allowed disabled:opacity-50 {option.id === value ? 'bg-signal/10 font-medium text-signal' : 'text-fg-muted hover:text-fg'}"
				aria-pressed={option.id === value}
				{disabled}
				onclick={() => option.id !== value && onchange(option.id)}
			>
				{option.label}
			</button>
		{/each}
	</div>
</div>
