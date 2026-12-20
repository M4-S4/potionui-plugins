<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { createDataset } from '../lib/client.js';
	import { RECIPES, datasetFields, emptyForm, formErrors } from '../lib/datasetForm.js';

	let { api, onCreated, onCancel } = $props();

	let form = $state(emptyForm());
	let tried = $state(false);
	let busy = $state(false);
	let refusal = $state('');

	const errors = $derived(tried ? formErrors(form) : {});

	async function submit(event) {
		event.preventDefault();
		tried = true;
		if (Object.keys(formErrors(form)).length) return;
		busy = true;
		const result = await createDataset(api, datasetFields(form));
		busy = false;
		if (result.ok) onCreated(result.data);
		else refusal = result.error.message;
	}
</script>

<form class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4" onsubmit={submit} novalidate>
	<h2 class="text-md font-semibold text-fg">New dataset</h2>
	<div class="grid gap-3 sm:grid-cols-2">
		<label class={LABEL}>
			Name
			<input class={FIELD} bind:value={form.name} />
			{#if errors.name}<span class={FIELD_ERROR}>{errors.name}</span>{/if}
		</label>
		<label class={LABEL}>
			Recipe
			<select class={FIELD} bind:value={form.recipe}>
				{#each RECIPES as recipe (recipe.id)}
					<option value={recipe.id}>{recipe.label}</option>
				{/each}
			</select>
			{#if errors.recipe}<span class={FIELD_ERROR}>{errors.recipe}</span>{/if}
		</label>
		<label class={LABEL}>
			Trigger word
			<input class={FIELD} bind:value={form.trigger_word} autocomplete="off" spellcheck="false" />
			<span class="text-xs text-fg-subtle">A rare word that will call the trained subject in a prompt.</span>
			{#if errors.trigger_word}<span class={FIELD_ERROR}>{errors.trigger_word}</span>{/if}
		</label>
		<label class={LABEL}>
			Class word
			<input class={FIELD} bind:value={form.class_word} />
			<span class="text-xs text-fg-subtle">What the subject is, such as woman, man or dog.</span>
			{#if errors.class_word}<span class={FIELD_ERROR}>{errors.class_word}</span>{/if}
		</label>
	</div>
	<label class="flex items-start gap-2 text-sm text-fg">
		<input type="checkbox" class="mt-0.5" bind:checked={form.consent} />
		<span>The person shown in the images I will add agreed to have a LoRA trained on their likeness.</span>
	</label>
	{#if errors.consent}<span class={FIELD_ERROR}>{errors.consent}</span>{/if}
	{#if refusal}<Notice tone="danger" text={refusal} />{/if}
	<div class="flex gap-2">
		<ActionButton variant="primary" type="submit" disabled={busy}>Create dataset</ActionButton>
		<ActionButton onclick={onCancel}>Cancel</ActionButton>
	</div>
</form>
