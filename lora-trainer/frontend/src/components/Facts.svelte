<script>
	import Block from './Block.svelte';

	let { title, facts } = $props();
</script>

<Block {title} plain>
	<dl class="divide-y divide-line rounded-lg border border-line-strong bg-surface-2">
		{#each facts as [name, value] (name)}
			<div class="flex flex-wrap gap-x-3 px-3 py-2 text-sm">
				<dt class="font-semibold text-fg">{name}</dt>
				<dd class="min-w-0 break-words text-fg-muted">{value}</dd>
			</div>
		{/each}
	</dl>
</Block>
