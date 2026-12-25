<script>
	import ActionButton from './ActionButton.svelte';
	import Icon from './Icon.svelte';
	import Segmented from './Segmented.svelte';
	import { FIELD } from './field.js';
	import { PER_PROMPT, PER_PROMPT_LIMIT, PROMPTS, PROMPTS_LIMIT } from '../lib/runForm.js';

	let { form = $bindable(), original } = $props();

	const AMOUNTS = Array.from({ length: PER_PROMPT_LIMIT }, (_, index) => ({ id: index + 1, label: String(index + 1) }));

	const prompts = $derived(form[PROMPTS]);
	const changed = $derived(JSON.stringify(prompts) !== JSON.stringify(original));
	const write = (next) => (form = { ...form, [PROMPTS]: next });
</script>

<div class="col-span-2 flex flex-col gap-2">
	<span class="text-sm text-fg-muted">Prompts</span>
	{#each prompts as _, index (index)}
		<div class="flex items-start gap-1.5">
			<textarea class="{FIELD} min-h-16 resize-y" aria-label="Prompt {index + 1}" value={prompts[index]} oninput={(event) => write(prompts.with(index, event.currentTarget.value))}></textarea>
			{#if prompts.length > 1}
				<button type="button" class="mt-1.5 shrink-0 p-1 text-fg-subtle hover:text-danger" aria-label="Remove prompt {index + 1}" onclick={() => write(prompts.toSpliced(index, 1))}><Icon name="close" size="h-3.5 w-3.5" /></button>
			{/if}
		</div>
	{/each}
	<div class="flex flex-wrap items-center gap-2">
		<ActionButton disabled={prompts.length >= PROMPTS_LIMIT} onclick={() => write([...prompts, ''])}><Icon name="plus" size="h-3.5 w-3.5" />Add a prompt</ActionButton>
		{#if changed && original.length}<ActionButton onclick={() => write([...original])}>Reset</ActionButton>{/if}
		<span class="ml-auto font-mono text-xs text-fg-subtle">{prompts.length} of {PROMPTS_LIMIT}</span>
	</div>
	<Segmented label="Images per prompt" options={AMOUNTS} value={form[PER_PROMPT]} onchange={(amount) => (form = { ...form, [PER_PROMPT]: amount })} />
</div>
