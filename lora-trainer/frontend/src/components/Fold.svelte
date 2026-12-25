<script>
	import Icon from './Icon.svelte';

	let { title, text = '', children } = $props();
</script>

<details class="lt-fold rounded-lg border border-line-strong bg-surface-2">
	<summary class="flex cursor-pointer list-none items-center gap-2.5 rounded-lg px-3 py-2.5 hover:bg-surface-3">
		<span class="shrink-0 text-base font-semibold text-fg">{title}</span>
		<span class="min-w-0 truncate text-sm text-fg-muted">{text}</span>
		<span class="lt-fold-mark ml-auto text-fg-subtle"><Icon name="down" size="h-3.5 w-3.5" /></span>
	</summary>
	<div class="grid grid-cols-2 items-start gap-3 px-3 pb-3 pt-1">{@render children()}</div>
</details>
