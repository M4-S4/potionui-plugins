<script>
	let { label, value, percent = null, tone = 'success' } = $props();

	const BARS = { success: 'bg-success', warning: 'bg-warning', danger: 'bg-danger', muted: 'bg-fg-muted' };
</script>

<div class="flex min-w-0 flex-col">
	<span class="font-mono text-xs uppercase tracking-wide text-fg-subtle">{label}</span>
	<span class="text-base font-semibold text-fg">{value}</span>
	{#if percent !== null}
		<span class="mt-1 h-1.5 w-36 overflow-hidden rounded-full bg-surface-3" aria-hidden="true">
			<span class="block h-full rounded-full {BARS[tone]}" style="width: {percent}%"></span>
		</span>
	{/if}
</div>
