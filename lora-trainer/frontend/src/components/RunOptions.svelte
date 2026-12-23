<script>
	import { boundNote, extraSides, fitToSteps, isExtra, optionSummaries, qualityNote, toggleExtra, withResolution } from '../lib/newRun.js';
	import { FIELD, LABEL } from './field.js';

	let { form = $bindable(), choices, fixed = [] } = $props();

	const FIXED_NOTE = 'As in the LoRA this run starts from.';

	const EXPERT_NUMBERS = [
		['rank', 'Rank'],
		['alpha', 'Alpha'],
		['learning_rate', 'Learning rate'],
		['warmup_steps', 'Warmup steps'],
		['seed', 'Seed']
	];
	const STEPS = 'max_steps';
	const QUALITY_OPTIONS = [
		['anchor_weight', 'Anchor weight', 'Keeps the changes of the LoRA small, so the person shows up less in images without the trigger word. 0 turns it off.'],
		['rank_floor', 'Rank at high noise', 'Trains only this many ranks on the noisiest steps and every rank on the clearest ones, which can help with few images. 0 turns it off.'],
		['face_weight', 'Weight outside the face', 'From 0 to 1. Below 1, the training cares less about what lies outside the face found on each image. 1 turns it off.'],
		['preservation', 'Preservation weight', 'The strength behind Trigger word only, above. Keeps the images of the class word without the trigger word close to the base model. 0 turns it off.'],
		['preservation_every', 'Preserve every (steps)', 'Does the preservation on one step out of this many, to save time. 1 does it on every step. Has no effect while the preservation weight is 0.']
	];
	const KIND_LABELS = { lora: 'LoRA', lokr: 'LoKr, smaller file' };
	const KIND_HELP = 'LoKr trains a Kronecker product instead of two low-rank matrices: the file is smaller. Fused attention layers stay LoRA.';
	const QUALITY_HELP = 'These options are off by default. Only the anchor and the preservation were measured, on one character: preservation at 1 on every step gave the best result, the lighter settings gave little. Change one at a time to compare.';
	const EXTRA_HELP = 'Each image is also trained at the sizes ticked here. A smaller size makes the steps shorter on average; the cached images take more room on disk.';
	const DROPOUT_HELP = 'The share of the steps trained without the caption, from 0 to less than 1: 0.05 is 5 % of them. 0 turns it off.';
	const SIDE_HELP = 'The size of each sample image, apart from the training resolution. At 768x768 each image takes about half the time; the likeness scores stay close but are a little less sure.';

	let lowered = $state([]);
	const summaries = $derived(optionSummaries(form));

	function fit() {
		const result = fitToSteps(form);
		form = result.form;
		lowered = result.lowered;
	}
</script>

{#snippet number([name, label])}
	{@const note = fixed.includes(name) ? FIXED_NOTE : boundNote(name, lowered, form)}
	<div class="flex flex-col gap-1">
		<label class={LABEL}>
			{label}
			<input class={FIELD} type="number" step="any" bind:value={form[name]} disabled={fixed.includes(name)} onchange={name === STEPS ? fit : undefined} />
		</label>
		{#if note}<span class="text-xs text-fg-muted">{note}</span>{/if}
	</div>
{/snippet}

{#snippet group(title, summary, content)}
	<details class="p-4">
		<summary class="cursor-pointer">
			<span class="text-md font-semibold text-fg">{title}</span>
			<span class="ml-2 text-sm text-fg-muted">{summary}</span>
		</summary>
		<div class="grid gap-3 pt-3 sm:grid-cols-2 lg:grid-cols-4">{@render content()}</div>
	</details>
{/snippet}

<section class="divide-y divide-line rounded-lg border border-line bg-surface-1" aria-label="Settings">
	{#snippet steps()}
		{@render number([STEPS, 'Steps'])}
		{@render number(['checkpoint_every', 'Checkpoint every (steps)'])}
		<label class={LABEL}>
			Resolution
			<select class={FIELD} bind:value={form.resolution} onchange={() => (form = withResolution(form))}>
				{#each choices.resolution as choice (choice)}
					<option value={choice}>{choice}</option>
				{/each}
			</select>
		</label>
		<div class="flex flex-col gap-1 sm:col-span-2">
			<span class={LABEL}>Also train at</span>
			<div class="flex flex-wrap gap-4">
				{#each extraSides(choices.resolution, form) as side (side)}
					<label class="flex items-center gap-2 text-sm text-fg">
						<input type="checkbox" checked={isExtra(form, side)} onchange={(event) => (form = toggleExtra(form, side, event.currentTarget.checked))} />
						{side}x{side}
					</label>
				{/each}
			</div>
			<span class="text-xs text-fg-muted">{EXTRA_HELP}</span>
		</div>
		<label class="flex items-start gap-2 text-sm text-fg sm:col-span-2 lg:col-span-4">
			<input class="mt-1" type="checkbox" bind:checked={form.upscale} />
			<span class="flex flex-col gap-0.5">
				Upscale small images
				<span class="text-xs text-fg-muted">Images smaller than the training resolution are enlarged to it. Larger images are always reduced to it.</span>
			</span>
		</label>
	{/snippet}
	{@render group('Steps and sizes', summaries.steps, steps)}

	{#snippet samples()}
		{@render number(['sample_every', 'Samples every (steps)'])}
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
				<span class="text-xs text-fg-muted">Draws the sample prompts with {fixed.length ? 'the LoRA this run starts from' : 'the base model alone'}, to compare with the trained steps. Untick it to save one round of samples.</span>
			</span>
		</label>
		<label class="{LABEL} sm:col-span-2 lg:col-span-4">
			Sample prompts, one per line
			<textarea class="{FIELD} min-h-24 resize-y" bind:value={form.sample_prompts}></textarea>
		</label>
	{/snippet}
	{@render group('Sample images', summaries.samples, samples)}

	{#snippet expert()}
		{#each EXPERT_NUMBERS as entry (entry[0])}
			{@render number(entry)}
		{/each}
		<label class={LABEL}>
			Scheduler
			<select class={FIELD} bind:value={form.scheduler}>
				{#each choices.scheduler as choice (choice)}
					<option value={choice}>{choice}</option>
				{/each}
			</select>
		</label>
		<div class="flex flex-col gap-1 sm:col-span-2">
			<label class={LABEL}>
				Caption dropout
				<input class={FIELD} type="number" step="any" bind:value={form.caption_dropout} />
			</label>
			<span class="text-xs text-fg-muted">{DROPOUT_HELP}</span>
		</div>
		<fieldset class="flex flex-col gap-3 border-t border-line pt-3 sm:col-span-2 lg:col-span-4">
			<legend class="text-sm font-semibold text-fg">Quality, experimental</legend>
			<p class="text-xs text-fg-muted">{QUALITY_HELP}</p>
			<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
				{#each QUALITY_OPTIONS as [name, label, help] (name)}
					<div class="flex flex-col gap-1">
						<label class={LABEL}>
							{label}
							<input class={FIELD} type="number" step="any" bind:value={form[name]} />
						</label>
						<span class="text-xs text-fg-muted">{help}</span>
					</div>
				{/each}
			</div>
			<div class="flex flex-col gap-1 sm:max-w-xs">
				<label class={LABEL}>
					Adapter
					<select class={FIELD} bind:value={form.lora_kind} disabled={fixed.includes('lora_kind')}>
						{#each choices.lora_kind as kind (kind)}
							<option value={kind}>{KIND_LABELS[kind] ?? kind}</option>
						{/each}
					</select>
				</label>
				<span class="text-xs text-fg-muted">{fixed.includes('lora_kind') ? FIXED_NOTE : KIND_HELP}</span>
			</div>
		</fieldset>
	{/snippet}
	{@render group('Expert settings', summaries.expert, expert)}
</section>
