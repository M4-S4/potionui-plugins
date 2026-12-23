<script>
	let { variant = 'secondary', type = 'button', disabled = false, wide = false, pressed = undefined, onclick = undefined, children } = $props();

	const VARIANTS = {
		primary: 'bg-accent text-accent-contrast hover:bg-accent-hover',
		secondary: 'border border-line-strong bg-surface-2 text-fg hover:border-line-hover',
		danger: 'border border-danger/40 text-danger hover:bg-danger/10'
	};
</script>

<button
	{type}
	{disabled}
	{onclick}
	aria-pressed={pressed}
	class="inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50 {VARIANTS[variant]} {wide ? 'w-full justify-center py-2' : ''} {pressed ? 'ring-1 ring-accent' : ''}"
>
	{@render children()}
</button>
