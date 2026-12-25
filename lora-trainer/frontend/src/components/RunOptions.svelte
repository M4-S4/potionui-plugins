<script>
	import { FIELD, LABEL } from './field.js';
	import { qualityNote } from '../lib/baseModels.js';
	import { boundNote, extraSides, fitToSteps, isExtra, optionSummaries, toggleExtra, withResolution } from '../lib/runForm.js';

	let { form = $bindable(), choices, fixed = [] } = $props();

	const FIXED_NOTE = 'As in the LoRA this run starts from.';
	const STEPS = 'max_steps';
	const RANK = 'rank';
	const ALPHA_HELP = 'Usually the same as the rank: it follows the rank as long as the two are equal.';
	const EXPERT_NUMBERS = [
		[RANK, 'Rank'],
		['alpha', 'Alpha', ALPHA_HELP],
		['learning_rate', 'Learning rate'],
		['warmup_steps', 'Warmup steps'],
		['seed', 'Seed']
	];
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
	const UPSCALE_HELP = 'Images smaller than the training resolution are enlarged to it. Larger images are always reduced to it.';
	const DROPOUT_HELP = 'The share of the steps trained without the caption, from 0 to less than 1: 0.05 is 5 % of them. 0 turns it off.';
	const SIDE_HELP = 'The size of each sample image, apart from the training resolution. At 768x768 each image takes about half the time; the likeness scores stay close but are a little less sure.';
	const HELP = 'text-xs text-fg-muted';
	const TWO_COLUMNS = 'sm:col-span-2';
	const FULL_ROW = 'sm:col-span-2 lg:col-span-4';

	let lowered = $state([]);
	let paired = false;
	const summaries = $derived(optionSummaries(form));

	const plain = (values) => values.map((value) => ({ value, label: value }));
	const squares = (sides) => sides.map((side) => ({ value: side, label: `${side}x${side}` }));

	function pair() {
		paired = form.alpha === form.rank;
	}

	function follow() {
		if (paired) form = { ...form, alpha: form.rank };
	}

	const CHANGED = { [STEPS]: fit, [RANK]: follow };

	function fit() {
		const result = fitToSteps(form);
		form = result.form;
		lowered = result.lowered;
	}
</script>

{#snippet number([name, label, help = ''], span = '')}
	{@const note = fixed.includes(name) ? FIXED_NOTE : help || boundNote(name, lowered, form)}
	<div class="flex flex-col gap-1 {span}">
		<label class={LABEL}>
			{label}
			<input class={FIELD} type="number" step="any" bind:value={form[name]} disabled={fixed.includes(name)} onfocus={name === RANK ? pair : undefined} onchange={CHANGED[name]} />
		</label>
		{#if note}<span class={HELP}>{note}</span>{/if}
	</div>
{/snippet}

{#snippet select(name, label, offered, onchange)}
	<label class={LABEL}>
		{label}
		<select class={FIELD} bind:value={form[name]} disabled={fixed.includes(name)} {onchange}>
			{#each offered as choice (choice.value)}
				<option value={choice.value}>{choice.label}</option>
			{/each}
		</select>
	</label>
{/snippet}

{#snippet helpedSelect(name, label, offered, help, span)}
	<div class="flex flex-col gap-1 {span}">
		{@render select(name, label, offered)}
		<span class={HELP}>{fixed.includes(name) ? FIXED_NOTE : help}</span>
	</div>
{/snippet}

{#snippet checkbox(name, label, help)}
	<label class="flex items-start gap-2 text-sm text-fg {FULL_ROW}">
		<input class="mt-1" type="checkbox" bind:checked={form[name]} />
		<span class="flex flex-col gap-0.5">
			{label}
			<span class={HELP}>{help}</span>
		</span>
	</label>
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
		{@render select('resolution', 'Resolution', plain(choices.resolution), () => (form = withResolution(form)))}
		<div class="flex flex-col gap-1 {TWO_COLUMNS}">
			<span class={LABEL}>Also train at</span>
			<div class="flex flex-wrap gap-4">
				{#each extraSides(choices.resolution, form) as side (side)}
					<label class="flex items-center gap-2 text-sm text-fg">
						<input type="checkbox" checked={isExtra(form, side)} onchange={(event) => (form = toggleExtra(form, side, event.currentTarget.checked))} />
						{side}x{side}
					</label>
				{/each}
			</div>
			<span class={HELP}>{EXTRA_HELP}</span>
		</div>
		{@render checkbox('upscale', 'Upscale small images', UPSCALE_HELP)}
	{/snippet}
	{@render group('Steps and sizes', summaries.steps, steps)}

	{#snippet samples()}
		{@render number(['sample_every', 'Samples every (steps)'])}
		{@render helpedSelect('sample_quality', 'Sample quality', choices.sample_quality, qualityNote(choices.sample_quality, form.sample_quality), TWO_COLUMNS)}
		{@render helpedSelect('sample_side', 'Sample size', squares(choices.sample_side), SIDE_HELP, TWO_COLUMNS)}
		{@render checkbox(
			'samples_at_start',
			'Samples before training',
			`Draws the sample prompts with ${fixed.length ? 'the LoRA this run starts from' : 'the base model alone'}, to compare with the trained steps. Untick it to save one round of samples.`
		)}
		<label class="{LABEL} {FULL_ROW}">
			Sample prompts, one per line
			<textarea class="{FIELD} min-h-24 resize-y" bind:value={form.sample_prompts}></textarea>
		</label>
	{/snippet}
	{@render group('Sample images', summaries.samples, samples)}

	{#snippet expert()}
		{#each EXPERT_NUMBERS as entry (entry[0])}
			{@render number(entry)}
		{/each}
		{@render select('scheduler', 'Scheduler', plain(choices.scheduler))}
		{@render number(['caption_dropout', 'Caption dropout', DROPOUT_HELP], TWO_COLUMNS)}
		<fieldset class="flex flex-col gap-3 border-t border-line pt-3 {FULL_ROW}">
			<legend class="text-sm font-semibold text-fg">Quality, experimental</legend>
			<p class={HELP}>{QUALITY_HELP}</p>
			<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
				{#each QUALITY_OPTIONS as entry (entry[0])}
					{@render number(entry)}
				{/each}
			</div>
			{@render helpedSelect('lora_kind', 'Adapter', choices.lora_kind.map((kind) => ({ value: kind, label: KIND_LABELS[kind] ?? kind })), KIND_HELP, 'sm:max-w-xs')}
		</fieldset>
	{/snippet}
	{@render group('Expert settings', summaries.expert, expert)}
</section>
