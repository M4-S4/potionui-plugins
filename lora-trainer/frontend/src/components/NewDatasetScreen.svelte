<script>
	import { untrack } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import Bar from './Bar.svelte';
	import DatasetSettings from './DatasetSettings.svelte';
	import EmptyState from './EmptyState.svelte';
	import Notice from './Notice.svelte';
	import Pane from './Pane.svelte';
	import Screen from './Screen.svelte';
	import Stage from './Stage.svelte';
	import { FIELD_ERROR } from './field.js';
	import { createDataset } from '../lib/client.js';
	import { datasetFields, emptyForm, formErrors, recipeOf } from '../lib/datasetForm.js';
	import { DATASET } from '../lib/view.js';

	let { api, recipes, onCreated, onCancel = undefined } = $props();

	let form = $state(untrack(() => emptyForm(recipes)));
	let tried = $state(false);
	let busy = $state(false);
	let refusal = $state('');

	const errors = $derived(tried ? formErrors(form, recipes) : {});

	async function submit(event) {
		event.preventDefault();
		tried = true;
		if (Object.keys(formErrors(form, recipes)).length) return;
		busy = true;
		const result = await createDataset(api, datasetFields(form));
		busy = false;
		if (result.ok) onCreated(result.data);
		else refusal = result.error.message;
	}
</script>

<Screen id={DATASET}>
	<Pane label="New dataset">
		<form class="flex flex-col gap-3" onsubmit={submit} novalidate>
			<DatasetSettings bind:form {recipes} {errors} onRecipe={(id) => (form.recipe = id)} />
			<label class="flex items-start gap-2 text-sm text-fg">
				<input type="checkbox" class="mt-0.5" bind:checked={form.consent} />
				<span>{recipeOf(recipes, form.recipe)?.consent}</span>
			</label>
			{#if errors.consent}<span class={FIELD_ERROR}>{errors.consent}</span>{/if}
			{#if refusal}<Notice tone="danger" text={refusal} />{/if}
			<div class="flex gap-2">
				<ActionButton variant="primary" type="submit" disabled={busy}>Create dataset</ActionButton>
				{#if onCancel}<ActionButton onclick={onCancel}>Cancel</ActionButton>{/if}
			</div>
		</form>
	</Pane>
	<Stage>
		<EmptyState title="New dataset" text="A dataset holds the images of one subject and their captions. Fill in the fields and create it, then add its images here." />
	</Stage>
	<Bar over="New dataset" title="Not ready yet" text="Create the dataset, then add its images" />
</Screen>
