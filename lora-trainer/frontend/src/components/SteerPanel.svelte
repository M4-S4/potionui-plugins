<script>
	import ActionButton from './ActionButton.svelte';
	import { FIELD, LABEL } from './field.js';
	import { checkpointRun, sampleRun, setPeriods } from '../lib/client.js';
	import { toast } from '../lib/host.js';
	import { periodsBody, sampleBody, settingsForm, steerActions } from '../lib/steer.js';

	let { api, run, settings = $bindable(), resumable, onChanged } = $props();

	const host = () => window.__potionui;
	const actions = $derived(steerActions(run));

	let prompt = $state('');
	let busy = $state(false);

	async function ask(call, done) {
		busy = true;
		const result = await call();
		busy = false;
		if (!result.ok) return toast(host(), 'error', result.error.message);
		done(result.data);
	}

	function checkpoint() {
		ask(() => checkpointRun(api, run.id), () => toast(host(), 'success', 'A checkpoint is saved after the current step.'));
	}

	function sample() {
		ask(
			() => sampleRun(api, run.id, sampleBody(prompt)),
			() => {
				prompt = '';
				toast(host(), 'success', 'Samples are drawn after the current step.');
			}
		);
	}

	function apply() {
		ask(
			() => setPeriods(api, run.id, periodsBody(settings)),
			(data) => {
				settings = { ...settingsForm(data), learning_rate: settings.learning_rate };
				toast(host(), 'success', 'The new periods are saved.');
				onChanged(data);
			}
		);
	}
</script>

{#if actions.now || actions.periods}
	<section class="flex flex-col gap-4 rounded-lg border border-line bg-surface-1 p-4">
		<h2 class="text-md font-semibold text-fg">Control</h2>
		{#if actions.now}
			<div class="flex flex-col gap-2">
				<div class="flex flex-wrap items-end gap-3">
					<label class="{LABEL} min-w-64 flex-1">
						Sample prompt
						<input class={FIELD} type="text" maxlength="500" placeholder="Leave empty to draw the sample prompts of the run" bind:value={prompt} />
					</label>
					<ActionButton disabled={busy} onclick={sample}>Draw samples now</ActionButton>
					<ActionButton disabled={busy} onclick={checkpoint}>Save a checkpoint now</ActionButton>
				</div>
				<p class="text-xs text-fg-muted">
					A new prompt loads the text encoder on the processor first, so training pauses for about a minute. Samples of a new prompt
					are not used for the identity score.
				</p>
			</div>
		{/if}
		{#if actions.periods && settings}
			<div class="flex flex-wrap items-end gap-3">
				<label class={LABEL}>
					Checkpoint every (steps)
					<input class={FIELD} type="number" min="1" step="1" bind:value={settings.checkpoint_every} />
				</label>
				<label class={LABEL}>
					Samples every (steps, 0 for none)
					<input class={FIELD} type="number" min="0" step="1" bind:value={settings.sample_every} />
				</label>
				<ActionButton disabled={busy} onclick={apply}>Apply periods</ActionButton>
			</div>
		{/if}
		{#if resumable && settings}
			<label class="{LABEL} max-w-xs">
				Learning rate when resumed
				<input class={FIELD} type="number" step="any" min="0" bind:value={settings.learning_rate} />
			</label>
		{/if}
	</section>
{/if}
