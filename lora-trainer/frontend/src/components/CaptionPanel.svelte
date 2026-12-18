<script>
	import ActionButton from './ActionButton.svelte';
	import { canResume, isFailed, isRunning, jobLine, jobPercent, startBlocker } from '../lib/captions.js';

	let { job, writer, uncaptioned, template, showTemplate = $bindable(), busy, onStart, onCancel } = $props();

	const running = $derived(isRunning(job));
	const blocker = $derived(startBlocker(writer, uncaptioned));
	const line = $derived(jobLine(job));
</script>

<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
	<div class="flex flex-wrap items-center gap-2">
		<h2 class="mr-auto text-md font-semibold text-fg">Captions</h2>
		<ActionButton onclick={() => (showTemplate = !showTemplate)}>{showTemplate ? 'Hide' : 'Show'} trigger and class</ActionButton>
		{#if running}
			<ActionButton variant="danger" disabled={busy} onclick={onCancel}>Cancel captioning</ActionButton>
		{:else}
			<ActionButton variant="primary" disabled={busy || Boolean(blocker)} onclick={onStart}>
				{canResume(job, uncaptioned) ? 'Resume captioning' : 'Write captions automatically'}
			</ActionButton>
		{/if}
	</div>
	{#if template}
		<p class="text-xs text-fg-muted">
			Training puts “{template.trim()}” at the start of every caption by itself, so write only the pose, framing, clothing, setting and light.
			An image may have up to three caption variants; training picks one of its captions at random at each step.
		</p>
	{/if}
	{#if !running && blocker}
		<p class="text-sm text-fg-muted">{blocker}</p>
	{/if}
	{#if running}
		<div class="h-1.5 overflow-hidden rounded-full bg-surface-3" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={jobPercent(job)}>
			<div class="h-full bg-accent transition-all" style="width: {jobPercent(job)}%"></div>
		</div>
	{/if}
	{#if line}
		<p class="text-sm {isFailed(job) ? 'text-danger' : 'text-fg-muted'}">{line}</p>
	{/if}
</section>
