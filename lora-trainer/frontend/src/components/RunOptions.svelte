<script>
	import Fold from './Fold.svelte';
	import PromptsEditor from './PromptsEditor.svelte';
	import { FIELD, LABEL } from './field.js';
	import { qualityNote } from '../lib/baseModels.js';
	import { boundNote, extraSides, fitToSteps, isExtra, optionSummaries, toggleExtra, withResolution } from '../lib/runForm.js';

	let { form = $bindable(), choices, recipe, fixed = [], prompts, samplesText } = $props();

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
		['anchor_weight', 'Anchor weight', 'Keeps the changes of the LoRA small, so what you trained shows up less in images without the trigger word. 0 turns it off.'],
		['rank_floor', 'Rank at high noise', 'Trains only this many ranks on the noisiest steps and every rank on the clearest ones, which can help with few images. 0 turns it off.'],
		['face_weight', 'Weight outside the face', 'From 0 to 1. Below 1, the training cares less about what lies outside the face found on each image. 1 turns it off.'],
		['weight_on_face', 'Weight on the face', 'From 0 to 1. Below 1, the training cares less about the face found on each image, so that the LoRA learns less of the people. 1 turns it off.'],
		['preservation', 'Preservation weight', 'The strength behind Trigger word only. Keeps the images of the class word without the trigger word close to the base model. 0 turns it off.'],
		['preservation_every', 'Preserve every (steps)', 'Does the preservation on one step out of this many, to save time. 1 does it on every step. Has no effect while the preservation weight is 0.'],
		['ema_decay', 'Weight averaging', 'From 0 to 0.9999. Every checkpoint and sample then uses a running average of the last steps instead of the weights of one step: 0.98 averages about 50 steps. 0 turns it off.']
	];
	const SHOWN_WHEN = { face_weight: ({ likeness }) => likeness === 'face', weight_on_face: ({ shows_people: people }) => people === true };
	const KIND_LABELS = { lora: 'LoRA', lokr: 'LoKr, smaller file' };
	const KIND_HELP = 'LoKr trains a Kronecker product instead of two low-rank matrices: the file is smaller. Fused attention layers stay LoRA.';
	const QUALITY_HELP = 'These options are off by default, except the preservation for every type but Character on MOSS-Image. Only the anchor, the preservation and the weight averaging were measured, on one character and, for the preservation, one style, one object, one creature, one outfit, one room and one pose: preservation at 1 on every step gave the best result, the lighter settings gave little, and so did the weight averaging. Change one at a time to compare.';
	const EXTRA_HELP = 'Each image is also trained at the sizes ticked here. A smaller size makes the steps shorter on average; the cached images take more room on disk.';
	const UPSCALE_HELP = 'Images smaller than the training resolution are enlarged to it. Larger images are always reduced to it.';
	const DROPOUT_HELP = 'The share of the steps trained without the caption, from 0 to less than 1: 0.05 is 5 % of them. 0 turns it off.';
	const SIDE_HELP = 'The size of each sample image, apart from the training resolution. At 768x768 each image takes about half the time; the likeness scores stay close but are a little less sure.';
	const HELP = 'text-xs text-fg-muted';
	const FULL_ROW = 'col-span-2';

	let lowered = $state([]);
	let paired = false;
	const qualityOptions = $derived(QUALITY_OPTIONS.filter(([name]) => !SHOWN_WHEN[name] || (recipe && SHOWN_WHEN[name](recipe))));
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

<Fold title="Steps and sizes" text={summaries.steps}>
	{@render number([STEPS, 'Steps'])}
	{@render number(['checkpoint_every', 'Checkpoint every (steps)'])}
	{@render select('resolution', 'Resolution', plain(choices.resolution), () => (form = withResolution(form)))}
	<div class="flex flex-col gap-1 {FULL_ROW}">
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
</Fold>

<Fold title="Sample images" text={summaries.samples}>
	<PromptsEditor bind:form original={prompts} />
	{#if samplesText}<p class="text-xs text-fg-muted {FULL_ROW}">{samplesText}</p>{/if}
	{@render number(['sample_every', 'Samples every (steps)'])}
	{@render helpedSelect('sample_quality', 'Sample quality', choices.sample_quality, qualityNote(choices.sample_quality, form.sample_quality), FULL_ROW)}
	{@render helpedSelect('sample_side', 'Sample size', squares(choices.sample_side), SIDE_HELP, FULL_ROW)}
	{@render checkbox(
		'samples_at_start',
		'Samples before training',
		`Draws the sample prompts with ${fixed.length ? 'the LoRA this run starts from' : 'the base model alone'}, to compare with the trained steps. Untick it to save one round of samples.`
	)}
</Fold>

<Fold title="Expert settings" text={summaries.expert}>
	{#each EXPERT_NUMBERS as entry (entry[0])}
		{@render number(entry)}
	{/each}
	{@render select('scheduler', 'Scheduler', plain(choices.scheduler))}
	{@render number(['caption_dropout', 'Caption dropout', DROPOUT_HELP], FULL_ROW)}
	<fieldset class="flex flex-col gap-3 border-t border-line pt-3 {FULL_ROW}">
		<legend class="text-sm font-semibold text-fg">Quality, experimental</legend>
		<p class={HELP}>{QUALITY_HELP}</p>
		<div class="grid grid-cols-2 items-start gap-3">
			{#each qualityOptions as entry (entry[0])}
				{@render number(entry)}
			{/each}
		</div>
		{@render helpedSelect('lora_kind', 'Adapter', choices.lora_kind.map((kind) => ({ value: kind, label: KIND_LABELS[kind] ?? kind })), KIND_HELP, FULL_ROW)}
	</fieldset>
</Fold>
