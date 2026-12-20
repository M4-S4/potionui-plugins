<script>
	let { title, tone, messages } = $props();

	const TONES = { danger: 'text-danger', warning: 'text-warning' };
</script>

{#if messages.length}
	<div class="flex flex-col gap-1.5">
		<h3 class="text-sm font-semibold {TONES[tone]}">{title}</h3>
		<ul class="flex flex-col gap-1 text-sm text-fg">
			{#each messages as message, index (index)}
				<li>{message}</li>
			{/each}
		</ul>
	</div>
{/if}
