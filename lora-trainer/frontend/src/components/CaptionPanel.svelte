<script>
	import ActionButton from './ActionButton.svelte';
	import Block from './Block.svelte';
	import Segmented from './Segmented.svelte';
	import { canResume, isFailed, isRunning, jobLine, jobPercent, modelStyleNote, startBlocker, styleHelp, styleLabel } from '../lib/captions.js';

	let { job, writer, uncaptioned, style, modelStyle, family, busy, onStyle, onStart, onCancel } = $props();

	const running = $derived(isRunning(job));
	const blocker = $derived(startBlocker(writer, uncaptioned));
	const line = $derived(jobLine(job));
	const template = $derived(job.template.trim());
	const styles = $derived(job.styles.map((id) => ({ id, label: styleLabel(id) })));
</script>

<Block title="Captions">
	{#if styles.length > 1}
		<div class="flex flex-col gap-1">
			<Segmented label="Caption type" options={styles} value={style} onchange={onStyle} />
			<p class="text-xs text-fg-subtle">{modelStyleNote(style, modelStyle, family)} {styleHelp(style)}</p>
		</div>
	{/if}
	{#if template}
		<p class="text-xs text-fg-muted">Training puts “{template}” at the start of every caption by itself, so write only the pose, framing, clothing, setting and light.</p>
	{/if}
	{#if running}
		<div class="h-1.5 overflow-hidden rounded-full bg-surface-3" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow={jobPercent(job)}>
			<div class="h-full bg-signal transition-all" style="width: {jobPercent(job)}%"></div>
		</div>
	{/if}
	{#if line}<p class="text-sm {isFailed(job) ? 'text-danger' : 'text-fg-muted'}">{line}</p>{/if}
	<div>
		{#if running}
			<ActionButton variant="danger" disabled={busy} onclick={onCancel}>Cancel captioning</ActionButton>
		{:else}
			<ActionButton disabled={busy || Boolean(blocker)} onclick={onStart}>{canResume(job, uncaptioned, style) ? 'Resume captioning' : 'Write captions automatically'}</ActionButton>
		{/if}
	</div>
	{#if !running && blocker}<p class="text-xs text-fg-subtle">{blocker}</p>{/if}
</Block>
