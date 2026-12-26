<script>
	import { onDestroy, onMount, untrack } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import CaptionPanel from './CaptionPanel.svelte';
	import DatasetSettings from './DatasetSettings.svelte';
	import EmptyState from './EmptyState.svelte';
	import Facts from './Facts.svelte';
	import ImageAdder from './ImageAdder.svelte';
	import ItemEditor from './ItemEditor.svelte';
	import ItemTile from './ItemTile.svelte';
	import Pane from './Pane.svelte';
	import Screen from './Screen.svelte';
	import Stage from './Stage.svelte';
	import { ask, fail } from '../lib/browser.js';
	import { POLL_MS, isRunning, nextJob, otherTypeNote, readJob, readWriter } from '../lib/captions.js';
	import { cancelCaptions, getCaptionJob, getCaptionWriter, keepCaptions, listItems, startCaptions, updateDataset } from '../lib/client.js';
	import { consentChange, formErrors, recipeLabel, recipeOf } from '../lib/datasetForm.js';
	import { createItemEditor } from '../lib/itemEditor.js';
	import { ACTIVE, EXCLUDED, captionTypes, idsToSwitch, itemCounts, keepSelected, toggleSelected, withAdded } from '../lib/items.js';
	import { counted } from '../lib/values.js';
	import { DATASET } from '../lib/view.js';

	let { api, recipes, dataset, items = $bindable(), opened = $bindable(), hidden, thumbnails, modelStyle, family, onDataset, bar } = $props();

	const FIELDS = ({ name, recipe, trigger_word, class_word }) => ({ name, recipe, trigger_word, class_word });

	let form = $state(untrack(() => FIELDS(dataset)));
	let selected = $state.raw([]);
	let job = $state.raw(readJob(null));
	let writer = $state.raw(readWriter(null));
	let captionBusy = $state(false);
	let picked = $state(null);
	let timer = null;
	let closed = false;

	const datasetId = $derived(dataset.id);
	const style = $derived(picked ?? modelStyle);
	const editor = createItemEditor({ api: () => api, read: () => items, write: (changed) => (items = changed), style: () => style });
	const counts = $derived(itemCounts(items, style));
	const errors = $derived(formErrors({ ...form, consent: true }, recipes));
	const otherTypes = $derived(captionTypes(items, style));
	const position = $derived(items.findIndex((item) => item.id === opened) + 1);
	const captions = $derived(counts.uncaptioned ? `${counts.uncaptioned} missing` : 'none missing');
	const summary = $derived(items.length ? `${counts.active} active, ${counts.uncaptioned ? `${counted(counts.uncaptioned, 'has', 'have')} no caption` : 'every one has a caption'}` : '');

	onMount(load);

	$effect(() => {
		form = FIELDS(dataset);
	});

	async function load() {
		const [current, state] = await Promise.all([getCaptionJob(api, datasetId), getCaptionWriter(api)]);
		writer = readWriter(state.ok ? state.data : null);
		if (current.ok) follow(current.data);
	}

	onDestroy(() => {
		closed = true;
		clearTimeout(timer);
	});

	function follow(data) {
		const wasRunning = isRunning(job);
		clearTimeout(timer);
		job = nextJob(job, data);
		if (isRunning(job)) timer = setTimeout(poll, POLL_MS);
		else if (wasRunning) reloadItems();
	}

	async function poll() {
		const result = await getCaptionJob(api, datasetId);
		if (closed) return;
		if (result.ok) follow(result.data);
		else fail(result.error);
	}

	async function save(changes) {
		const result = await updateDataset(api, datasetId, changes);
		if (!result.ok) {
			form = FIELDS(dataset);
			return fail(result.error);
		}
		onDataset(result.data);
		poll();
	}

	function saveField(name) {
		if (!errors[name] && form[name] !== dataset[name]) save({ [name]: form[name] });
	}

	async function changeRecipe(recipe) {
		const consent = consentChange(recipes, dataset.recipe, recipe);
		if (consent && !(await ask({ title: `Change the type to ${recipeLabel(recipes, recipe)}`, message: consent, confirmLabel: 'I confirm' }))) return;
		await save({ recipe });
		reloadItems();
	}

	async function rewriteCaptions() {
		const message = `Replace ${counted(otherTypes.length, 'caption', 'captions')}, with the variants, by new ones written for ${recipeLabel(recipes, dataset.recipe)}? What you typed in them is lost.`;
		if (await ask({ title: 'Write the captions again', message, confirmLabel: 'Write again' })) captionJob((client, id, wanted) => startCaptions(client, id, wanted, true));
	}

	async function keepAll() {
		await captionJob(keepCaptions);
		reloadItems();
	}

	async function reloadItems() {
		const result = await listItems(api, datasetId);
		if (!result.ok) return fail(result.error);
		items = result.data ?? [];
		selected = keepSelected(selected, items);
	}

	async function captionJob(call) {
		captionBusy = true;
		const result = await call(api, datasetId, style);
		captionBusy = false;
		if (result.ok) follow(result.data);
		else fail(result.error);
	}

	async function setSelectedState(state) {
		for (const id of idsToSwitch(items, selected, state)) {
			if (!(await editor.setState(id, state))) return;
		}
	}

	async function remove(ids) {
		await editor.remove(ids, `Remove ${ids.length === 1 ? 'this image' : `these ${ids.length} images`} from the dataset? The images stay where they came from.`);
		selected = keepSelected(selected, items);
	}
</script>

<Screen id={DATASET} {hidden}>
	<Pane label="Dataset settings">
		{#if position}
			<ItemEditor
				item={items[position - 1]}
				{position}
				{thumbnails}
				template={job.template}
				{style}
				onCaption={editor.caption}
				onVariants={editor.vary}
				onSwitch={editor.switchState}
				onRemove={(item) => remove([item.id])}
				onClose={() => (opened = null)}
			/>
		{:else}
			<DatasetSettings bind:form {recipes} {errors} onSave={saveField} onRecipe={changeRecipe} />
			<CaptionPanel
				{job}
				{writer}
				uncaptioned={counts.uncaptioned}
				describe={recipeOf(recipes, dataset.recipe)?.captions_describe}
				otherType={otherTypeNote(otherTypes, recipes, dataset.recipe)}
				{style}
				{modelStyle}
				{family}
				busy={captionBusy}
				onStyle={(id) => (picked = id)}
				onStart={() => captionJob(startCaptions)}
				onCancel={() => captionJob(cancelCaptions)}
				onRewrite={rewriteCaptions}
				onKeep={keepAll}
			/>
			<Facts title="Check" facts={[['Images', `${counts.active} active, ${counts.excluded} excluded`], ['Captions', captions]]} />
		{/if}
	</Pane>
	<Stage title="Images" text={summary}>
		{#snippet actions()}
			<ImageAdder {api} {datasetId} primary={!items.length} onAdded={(added) => (items = withAdded(items, added))} />
		{/snippet}
		{#if selected.length}
			<div class="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface-2 px-3 py-2 text-sm">
				<span class="mr-auto text-fg">{selected.length} selected</span>
				<ActionButton onclick={() => setSelectedState(ACTIVE)}>Include</ActionButton>
				<ActionButton onclick={() => setSelectedState(EXCLUDED)}>Exclude</ActionButton>
				<ActionButton variant="danger" onclick={() => remove(selected)}>Remove</ActionButton>
				<ActionButton onclick={() => (selected = [])}>Clear selection</ActionButton>
			</div>
		{/if}
		{#if items.length}
			<ul class="lt-tiles">
				{#each items as item, index (item.id)}
					<ItemTile
						{item}
						position={index + 1}
						{thumbnails}
						{style}
						opened={opened === item.id}
						selected={selected.includes(item.id)}
						onSelect={(id) => (selected = toggleSelected(selected, id))}
						onOpen={(id) => (opened = opened === id ? null : id)}
					/>
				{/each}
			</ul>
		{:else}
			<EmptyState title="No image yet" text="Add images of the subject from your Library, your History or your Kits, or upload them from this computer." />
		{/if}
	</Stage>
	{@render bar()}
</Screen>
