<script>
	import Icon from './Icon.svelte';

	let { label, value, detail = '', on = false, lead = undefined, menu } = $props();

	let anchor = $state(null);
	let open = $state(false);
	const close = () => (open = false);
</script>

<div class="flex min-w-0" bind:this={anchor}>
	<button type="button" class="flex min-w-0 flex-col items-start justify-center px-2 leading-tight" aria-haspopup="dialog" aria-expanded={open} onclick={() => (open = !open)}>
		<span class="text-xs {on ? 'text-signal' : 'text-fg-subtle'}">{label}</span>
		<span class="flex min-w-0 max-w-full items-center gap-2 border-b border-line-strong pb-0.5 text-md font-semibold text-fg hover:border-line-hover">
			{@render lead?.()}
			<span class="min-w-0 truncate">{value}</span>
			{#if detail}<span class="shrink-0 font-mono text-xs font-normal text-fg-muted">{detail}</span>{/if}
			<span class="text-fg-subtle"><Icon name="down" size="h-3.5 w-3.5" /></span>
		</span>
	</button>
</div>
{#if open}{@render menu({ anchor, close })}{/if}
