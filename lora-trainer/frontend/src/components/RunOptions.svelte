<script>
	import { boundNote, fitToSteps, qualityNote } from '../lib/newRun.js';
	import { FIELD, LABEL } from './field.js';

	let { form = $bindable(), choices } = $props();

	const NUMBERS = [
		['rank', 'Rank'],
		['alpha', 'Alpha'],
		['learning_rate', 'Learning rate'],
		['max_steps', 'Steps'],
		['warmup_steps', 'Warmup steps'],
		['seed', 'Seed'],
		['checkpoint_every', 'Checkpoint every (steps)'],
		['sample_every', 'Samples every (steps)']
	];
	const SELECTS = [
		['resolution', 'Resolution'],
		['scheduler', 'Scheduler']
	];
	const STEPS = 'max_steps';
	const SIDE_HELP = 'The size of each sample image, apart from the training resolution. At 768x768 each image takes about half the time; the likeness scores stay close but are a little less sure.';

	let lowered = $state([]);

	function fit() {
		const result = fitToSteps(form);
		form = result.form;
		lowered = result.lowered;
	}
</script>

<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
	{#each NUMBERS as [name, label] (name)}
		{@const note = boundNote(name, lowered, form)}
		<div class="flex flex-col gap-1">
			<label class={LABEL}>
				{label}
				<input class={FIELD} type="number" step="any" bind:value={form[name]} onchange={name === STEPS ? fit : undefined} />
			</label>
			{#if note}
				<span class="truncate text-xs text-fg-muted" title={note}>{note}</span>
			{/if}
		</div>
	{/each}
	{#each SELECTS as [name, label] (name)}
		<label class={LABEL}>
			{label}
			<select class={FIELD} bind:value={form[name]}>
				{#each choices[name] as choice (choice)}
					<option value={choice}>{choice}</option>
				{/each}
			</select>
		</label>
	{/each}
	<div class="flex flex-col gap-1 sm:col-span-2">
		<label class={LABEL}>
			Sample quality
			<select class={FIELD} bind:value={form.sample_quality}>
				{#each choices.sample_quality as quality (quality.value)}
					<option value={quality.value}>{quality.label}</option>
				{/each}
			</select>
		</label>
		<span class="text-xs text-fg-muted">{qualityNote(choices.sample_quality, form.sample_quality)}</span>
	</div>
	<div class="flex flex-col gap-1 sm:col-span-2">
		<label class={LABEL}>
			Sample size
			<select class={FIELD} bind:value={form.sample_side}>
				{#each choices.sample_side as side (side)}
					<option value={side}>{side}x{side}</option>
				{/each}
			</select>
		</label>
		<span class="text-xs text-fg-muted">{SIDE_HELP}</span>
	</div>
	<label class="flex items-start gap-2 text-sm text-fg sm:col-span-2 lg:col-span-4">
		<input class="mt-1" type="checkbox" bind:checked={form.samples_at_start} />
		<span class="flex flex-col gap-0.5">
			Samples before training
			<span class="text-xs text-fg-muted">Draws the sample prompts with the base model alone, to compare with the trained steps. Untick it to save one round of samples.</span>
		</span>
	</label>
	<label class="flex items-start gap-2 text-sm text-fg sm:col-span-2 lg:col-span-4">
		<input class="mt-1" type="checkbox" bind:checked={form.upscale} />
		<span class="flex flex-col gap-0.5">
			Upscale small images
			<span class="text-xs text-fg-muted">Images smaller than the training resolution are enlarged to it. Larger images are always reduced to it.</span>
		</span>
	</label>
	<label class="{LABEL} sm:col-span-2 lg:col-span-4">
		Sample prompts, one per line
		<textarea class="{FIELD} min-h-24 resize-y" bind:value={form.sample_prompts}></textarea>
	</label>
</div>
