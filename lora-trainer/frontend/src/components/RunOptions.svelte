<script>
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
</script>

<div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
	{#each NUMBERS as [name, label] (name)}
		<label class={LABEL}>
			{label}
			<input class={FIELD} type="number" step="any" bind:value={form[name]} />
		</label>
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
	<label class="{LABEL} sm:col-span-2 lg:col-span-4">
		Sample prompts, one per line
		<textarea class="{FIELD} min-h-24 resize-y" bind:value={form.sample_prompts}></textarea>
	</label>
</div>
