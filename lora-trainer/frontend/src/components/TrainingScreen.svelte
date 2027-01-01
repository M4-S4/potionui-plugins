<script>
	import Block from './Block.svelte';
	import CachePanel from './CachePanel.svelte';
	import CheckFindings from './CheckFindings.svelte';
	import EmptyState from './EmptyState.svelte';
	import Estimates from './Estimates.svelte';
	import FileField from './FileField.svelte';
	import Fold from './Fold.svelte';
	import ItemTile from './ItemTile.svelte';
	import LiveRuns from './LiveRuns.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import Pane from './Pane.svelte';
	import PresetCards from './PresetCards.svelte';
	import RunOptions from './RunOptions.svelte';
	import Screen from './Screen.svelte';
	import Stage from './Stage.svelte';
	import { FIELD } from './field.js';
	import { filesSize } from '../lib/baseModels.js';
	import { samplesNote } from '../lib/estimate.js';
	import { createItemEditor } from '../lib/itemEditor.js';
	import { ACTIVE } from '../lib/items.js';
	import { COMPANIONS } from '../lib/preflight.js';
	import { SHAPE_OPTIONS } from '../lib/startFrom.js';
	import { counted } from '../lib/values.js';
	import { NEW_RUN } from '../lib/view.js';

	let { api, admin, recipe, training, items = $bindable(), hidden, thumbnails, liveRuns, onOpenRun, onOpenItem, bar } = $props();

	const base = $derived(training.base);
	const offer = $derived(training.offer);
	const active = $derived(items.map((item, index) => ({ item, position: index + 1 })).filter(({ item }) => item.state === ACTIVE));
	const editor = createItemEditor({ api: () => api, read: () => items, write: (changed) => (items = changed), style: () => training.captionStyle });
	const origin = $derived(training.starts.flatMap(({ checkpoints }) => checkpoints).find(({ id }) => id === training.startFrom));
</script>

<Screen id={NEW_RUN} {hidden}>
	<Pane label="Training settings">
		<LiveRuns shown={liveRuns} onOpen={onOpenRun} />
		{#if training.loadError}
			<LoadFailure text={training.loadError} onRetry={training.load} />
		{:else if base}
			{#if base.note}<p class="text-sm text-fg-muted">{base.note}</p>{/if}
			<Block title="Files" text={filesSize(base, training.chosen, offer.files)}>
				{#if base.singleFile}
					<p class="text-sm text-fg-muted">This model holds its own text encoder and VAE.</p>
				{:else}
					{#each COMPANIONS as entry (entry.role)}
						<FileField {entry} choices={offer.files[entry.role] ?? []} chosen={training.chosen[entry.role]} companion={offer.companions[entry.role]} onChoose={(id) => training.choose(entry.role, id)} />
					{/each}
				{/if}
				{#if admin}<CachePanel {api} />{/if}
			</Block>
			<PresetCards cards={training.cards} chosen={training.preset} timing={training.timing} onChoose={training.choosePreset} />
			<Block title="Advanced settings" plain>
				{#if training.starts.length}
					<Fold title="Start from" text={origin?.label ?? 'The base model alone'}>
						<div class="col-span-2 flex flex-col gap-1">
							<select class={FIELD} aria-label="Start from" value={training.startFrom} onchange={(event) => training.chooseStart(event.currentTarget.value)}>
								<option value="">The base model alone</option>
								{#each training.starts as run (run.id)}
									<optgroup label={run.label}>
										{#each run.checkpoints as checkpoint (checkpoint.id)}
											<option value={checkpoint.id}>{checkpoint.label}</option>
										{/each}
									</optgroup>
								{/each}
							</select>
							<span class="text-xs text-fg-subtle">{training.startFrom ? 'The run trains this LoRA further on this dataset, with its rank, alpha and adapter. Its steps count from 1.' : 'Or a LoRA you already trained on this base model, to train it further on this dataset.'}</span>
						</div>
					</Fold>
				{/if}
				{#if training.form}
					<RunOptions
						bind:form={training.form}
						choices={offer.choices}
						{recipe}
						fixed={training.startFrom ? SHAPE_OPTIONS : []}
						prompts={training.promptsOfPreset}
						samplesText={samplesNote(training.options, training.timing)}
					/>
				{/if}
				<Estimates {training} />
			</Block>
		{:else}
			<Block title="Model">
				<p class="text-sm text-fg-muted">Choose the model to train on in the Model menu, at the top. Its files, settings and times then appear here.</p>
			</Block>
			{#if admin}<CachePanel {api} />{/if}
		{/if}
	</Pane>
	<Stage title="Images to train on" text={counted(active.length, 'image', 'images')}>
		{#if training.findings}
			<CheckFindings report={training.findings} {items} {thumbnails} {editor} />
		{/if}
		{#if active.length}
			<ul class="lt-tiles">
				{#each active as { item, position } (item.id)}
					<ItemTile {item} {position} {thumbnails} style={training.captionStyle} onOpen={onOpenItem} />
				{/each}
			</ul>
		{:else}
			<EmptyState title="No image to train on" text="Add images in the Images tab, or include the ones you excluded." />
		{/if}
	</Stage>
	{@render bar()}
</Screen>
