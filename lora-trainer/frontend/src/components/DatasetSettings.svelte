<script>
	import Block from './Block.svelte';
	import TypeChoice from './TypeChoice.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { recipeOf } from '../lib/datasetForm.js';

	let { form = $bindable(), recipes, errors, onSave = undefined, onRecipe } = $props();

	const recipe = $derived(recipeOf(recipes, form.recipe));
</script>

{#snippet field(name, label, help, attributes = {})}
	<label class={LABEL}>
		{label}
		<input class={FIELD} bind:value={form[name]} onchange={() => onSave?.(name)} {...attributes} />
		{#if help}<span class="text-xs text-fg-subtle">{help}</span>{/if}
		{#if errors[name]}<span class={FIELD_ERROR}>{errors[name]}</span>{/if}
	</label>
{/snippet}

<Block title="Dataset">
	{@render field('name', 'Name')}
	<TypeChoice {recipes} value={form.recipe} onchange={onRecipe} />
	<div class="grid grid-cols-2 items-start gap-3">
		{@render field('trigger_word', 'Trigger word', 'A rare word that will call the trained subject in a prompt.', { autocomplete: 'off', spellcheck: false })}
		{@render field('class_word', 'Class word', recipe?.class_hint)}
	</div>
</Block>
