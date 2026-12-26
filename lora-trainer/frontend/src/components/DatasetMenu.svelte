<script>
	import ActionButton from './ActionButton.svelte';
	import Crumb from './Crumb.svelte';
	import Icon from './Icon.svelte';
	import PickerMenu from './PickerMenu.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { FIELD, FIELD_ERROR } from './field.js';
	import { ask, fail } from '../lib/browser.js';
	import { deleteDataset, updateDataset } from '../lib/client.js';
	import { nameError } from '../lib/datasetForm.js';
	import { datasetGroups } from '../lib/menus.js';
	import { counted } from '../lib/values.js';

	let { api, recipes, datasets, runs, thumbnails, currentId, on, canTrain, onOpen, onNew, onChanged, onRemoved } = $props();

	let acting = $state(null);
	let renaming = $state(null);

	const current = $derived(datasets.find(({ id }) => id === currentId) ?? null);
	const amount = $derived(counted(datasets.length, 'dataset', 'datasets'));

	async function rename(event) {
		event.preventDefault();
		if (nameError(renaming)) return;
		const result = await updateDataset(api, acting, { name: renaming });
		if (!result.ok) return fail(result.error);
		onChanged(result.data);
		acting = null;
		renaming = null;
	}

	async function remove(dataset, close) {
		close();
		const sure = await ask({
			title: 'Delete dataset',
			message: `Delete ${dataset.name} and its captions? The images stay where they came from.`,
			variant: 'danger',
			confirmLabel: 'Delete'
		});
		if (!sure) return;
		const result = await deleteDataset(api, dataset.id);
		if (!result.ok) return fail(result.error);
		onRemoved(dataset.id);
	}

	function toggle(id) {
		acting = acting === id ? null : id;
		renaming = null;
	}
</script>

{#snippet cover(dataset, size)}
	{#if dataset?.cover}<Thumbnail {thumbnails} source={dataset.cover} label="" {size} />{:else}<span class="flex shrink-0 items-center justify-center rounded bg-surface-3 text-fg-subtle {size}"><Icon name="image" size="h-1/2 w-1/2" /></span>{/if}
{/snippet}

<Crumb label="Dataset" value={current?.name ?? 'New dataset'} {on}>
	{#snippet lead()}{#if current}{@render cover(current, 'h-[18px] w-[18px]')}{/if}{/snippet}
	{#snippet menu({ anchor, close })}
		<PickerMenu
			label="Choose a dataset"
			placeholder="Search {amount}: name, type or trigger"
			empty="No dataset yet."
			{anchor}
			groupsFor={(query) => datasetGroups(datasets, runs, query, recipes)}
			current={currentId}
			onChoose={onOpen}
			onClose={() => {
				acting = null;
				close();
			}}
		>
			{#snippet thumb(row)}{@render cover(row.dataset, 'h-10 w-10')}{/snippet}
			{#snippet extra(row)}
				{#if acting === row.id}
					{#if renaming === null}
						<span class="flex gap-1.5 pr-1.5">
							<ActionButton onclick={() => (renaming = row.title)}>Rename</ActionButton>
							<ActionButton variant="danger" onclick={() => remove(row.dataset, close)}>Delete</ActionButton>
						</span>
					{:else}
						<form class="flex w-64 shrink-0 flex-col gap-1 py-1.5 pr-1.5" onsubmit={rename}>
							<span class="flex gap-1.5">
								<input class={FIELD} aria-label="New name of {row.title}" bind:value={renaming} />
								<ActionButton variant="primary" type="submit" disabled={Boolean(nameError(renaming))}>Save</ActionButton>
							</span>
							{#if nameError(renaming)}<span class={FIELD_ERROR}>{nameError(renaming)}</span>{/if}
						</form>
					{/if}
				{/if}
				<button type="button" class="mr-1 flex h-8 w-8 shrink-0 items-center justify-center rounded text-fg-muted hover:bg-surface-3 hover:text-fg" aria-label="Actions for {row.title}" aria-expanded={acting === row.id} onclick={() => toggle(row.id)}>
					<Icon name="more" />
				</button>
			{/snippet}
			{#snippet footer()}
				{#if canTrain}
					<ActionButton
						onclick={() => {
							close();
							onNew();
						}}><Icon name="plus" />New dataset</ActionButton
					>
				{/if}
				<span class="ml-auto font-mono">{amount}</span>
			{/snippet}
		</PickerMenu>
	{/snippet}
</Crumb>
