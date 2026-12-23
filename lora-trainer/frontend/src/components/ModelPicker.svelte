<script>
	import Notice from './Notice.svelte';
	import Panel from './Panel.svelte';
	import { FIELD, LABEL } from './field.js';
	import { choiceLabel, companionNote, familyLabel } from '../lib/baseModels.js';
	import { BASE_MODEL, COMPANIONS } from '../lib/preflight.js';

	let { offer, chosen = $bindable(), base, starts, startFrom, onStart } = $props();

	const family = $derived(familyLabel(offer.families, base?.family ?? offer.family));
	const companions = $derived(
		base?.singleFile
			? []
			: COMPANIONS.map((entry) => {
					const files = offer.files[entry.role] ?? [];
					const id = chosen[entry.role];
					const note = offer.companions[entry.role] ? companionNote(id, files, offer.companions[entry.role]) : '';
					return { ...entry, note, found: files.some((choice) => choice.id === id) };
				})
	);
	const toSet = $derived(companions.some(({ found, note }) => !found || note));
</script>

{#snippet modelField({ role, label, empty })}
	<label class={LABEL}>
		{label}
		<select class={FIELD} bind:value={chosen[role]}>
			<option value="">Choose a model</option>
			{#each offer.files[role] ?? [] as choice (choice.id)}
				<option value={choice.id} disabled={Boolean(choice.reason)}>{choiceLabel(choice)}</option>
			{/each}
		</select>
		{#if offer.files[role]?.length === 0}<span class="text-xs text-fg-subtle">{empty}</span>{/if}
	</label>
{/snippet}

<Panel title="Which model do you train on?">
	<div class="grid gap-3 sm:grid-cols-2">
		{@render modelField(BASE_MODEL)}
		{#if starts.length}
			<label class={LABEL}>
				Start from
				<select class={FIELD} value={startFrom} onchange={(event) => onStart(event.currentTarget.value)}>
					<option value="">The base model alone</option>
					{#each starts as run (run.id)}
						<optgroup label={run.label}>
							{#each run.checkpoints as checkpoint (checkpoint.id)}
								<option value={checkpoint.id}>{checkpoint.label}</option>
							{/each}
						</optgroup>
					{/each}
				</select>
				<span class="text-xs text-fg-subtle">{startFrom ? 'The run trains this LoRA further on this dataset, with its rank, alpha and adapter. Its steps count from 1.' : 'Or a LoRA you already trained on this base model, to train it further on this dataset.'}</span>
			</label>
		{/if}
	</div>
	{#if base && family}
		<p class="text-sm text-fg-muted">Model family: <span class="text-fg">{family}</span></p>
	{/if}
	{#if base?.note}<Notice tone="warning" text={base.note} />{/if}
	{#if base && companions.length}
		<details open={toSet}>
			<summary class="cursor-pointer text-sm text-fg-muted">
				{toSet ? 'Text encoder and VAE: check these files' : 'Text encoder and VAE: the recommended files were found'}
			</summary>
			<div class="grid gap-3 pt-3 sm:grid-cols-2">
				{#each companions as entry (entry.role)}
					<div class="flex flex-col gap-1">
						{@render modelField(entry)}
						{#if entry.note}<span class="text-xs text-warning">{entry.note}</span>{/if}
					</div>
				{/each}
			</div>
		</details>
	{/if}
</Panel>
