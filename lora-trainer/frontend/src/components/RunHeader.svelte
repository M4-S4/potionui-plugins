<script>
	import ActionButton from './ActionButton.svelte';
	import { resultLabel, waitText } from '../lib/runs.js';

	let { run, summary, actions, busy, onBack, onResults, onResult, onStop, onResume, onFinish, onCancel } = $props();
</script>

<div class="flex flex-wrap items-center gap-3">
	<ActionButton onclick={onBack}>All datasets</ActionButton>
	{#if run?.dataset_id}<ActionButton onclick={() => onResults(run.dataset_id)}>Back to the dataset</ActionButton>{/if}
	{#if summary}
		<div class="flex min-w-0 flex-1 flex-col">
			<h1 class="truncate text-lg font-semibold text-fg">{summary.state}</h1>
			<p class="text-xs text-fg-muted">{[summary.step, summary.queue, summary.intent].filter(Boolean).join(' · ')}</p>
			{#if summary.wait}
				<p class="text-xs text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</p>
			{/if}
			<p class="text-xs text-fg-subtle">
				{[summary.started && `Started ${summary.started.toLocaleString()}`, summary.finished && `Finished ${summary.finished.toLocaleString()}`].filter(Boolean).join(' · ')}
			</p>
		</div>
		{#if actions.stop}<ActionButton disabled={busy} onclick={onStop}>Stop</ActionButton>{/if}
		{#if actions.resume}<ActionButton variant="primary" disabled={busy} onclick={onResume}>Resume</ActionButton>{/if}
		{#if actions.finish}<ActionButton disabled={busy} onclick={onFinish}>Finish here</ActionButton>{/if}
		{#if actions.cancel}<ActionButton variant="danger" disabled={busy} onclick={onCancel}>Cancel</ActionButton>{/if}
		{#if actions.result}<ActionButton variant="primary" onclick={onResult}>{resultLabel(run)}</ActionButton>{/if}
	{/if}
</div>
