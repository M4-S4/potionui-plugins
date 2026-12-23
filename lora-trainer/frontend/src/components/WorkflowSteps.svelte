<script>
	let { steps } = $props();

	const tone = (step) => (step.current ? 'border-signal bg-signal/10 text-fg' : step.done ? 'border-line text-success' : 'border-line text-fg-muted');
</script>

<ol class="flex flex-wrap gap-2 text-xs" aria-label="Steps to a LoRA">
	{#each steps as step (step.id)}
		<li class="rounded-full border px-3 py-1 {tone(step)}" aria-current={step.current ? 'step' : undefined}>
			{#if step.done}<span class="mr-1" aria-hidden="true">✓</span><span class="sr-only">Done: </span>{/if}{step.label}{step.amount ? ` ${step.amount}` : ''}
		</li>
	{/each}
</ol>
