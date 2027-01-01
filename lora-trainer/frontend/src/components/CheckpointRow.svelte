<script>
	import ActionButton from './ActionButton.svelte';
	import SampleImage from './SampleImage.svelte';
	import { NO_SCORE } from '../lib/checkpoints.js';

	let { row, picked, ticked, mergeable, locked, samples, onPick, onOpen, onTick, onDraw, onRefine, onRemove } = $props();

	const TONES = { success: 'text-success', accent: 'text-accent', muted: 'text-fg-muted', subtle: 'text-fg-subtle' };
	const SMALL_BUTTON =
		'rounded-md border border-line-strong bg-surface-2 px-2 py-1 text-xs text-fg transition-colors hover:border-line-hover disabled:cursor-not-allowed disabled:opacity-50';
	const KEEP_PICK = 'input, label, .lt-open, .lt-remove';

	const scoreTone = $derived(!row.score ? 'text-fg-subtle' : row.best ? 'text-success' : 'text-fg');

	function pickOnClick(node) {
		const pick = (event) => {
			if (!event.target.closest(KEEP_PICK)) onPick();
		};
		node.addEventListener('click', pick);
		return () => node.removeEventListener('click', pick);
	}
</script>

<li
	{@attach pickOnClick}
	class="flex cursor-pointer flex-col gap-3 rounded-lg border p-3 sm:flex-row {picked ? 'border-fg bg-surface-2' : 'border-line bg-surface-1 hover:border-line-hover'}"
>
	<div class="lt-row-head flex min-w-0 flex-col gap-2">
		<button type="button" class="flex flex-col gap-1 text-left" aria-pressed={picked}>
			<span class="font-medium text-fg">{row.label}</span>
			<span class="flex flex-wrap gap-x-1.5 text-xs">
				{#each row.detail as badge, index (index)}
					{#if index}<span class="text-fg-subtle" aria-hidden="true">·</span>{/if}
					<span class={TONES[badge.tone]}>{badge.text}</span>
				{/each}
			</span>
			<span class="flex items-center gap-2">
				<span class="relative h-1.5 w-24 rounded bg-surface-3" aria-hidden="true">
					{#if row.bar}
						<span class="absolute inset-y-0 left-0 rounded {row.best ? 'bg-success' : 'bg-fg-subtle'}" style="width: {row.bar.fill}%"></span>
						{#if row.bar.band}
							<span class="absolute -top-1 h-3.5 rounded-sm bg-fg/20" style="left: {row.bar.band.left}%; width: {row.bar.band.width}%"></span>
						{/if}
					{/if}
				</span>
				<span class="font-mono text-sm {scoreTone}">{row.score || NO_SCORE}</span>
				<span class="font-mono text-xs text-fg-muted">{row.margin}</span>
			</span>
		</button>
		{#if row.draw || row.refine || mergeable || row.remove}
			<span class="flex flex-wrap items-center gap-2">
				{#if row.draw}
					<ActionButton disabled={locked || !row.ready} onclick={onDraw}>Draw samples</ActionButton>
				{/if}
				{#if row.refine}
					<button type="button" class={SMALL_BUTTON} disabled={locked || !row.ready} onclick={onRefine}>Refine +8</button>
				{/if}
				{#if mergeable}
					<label class="flex cursor-pointer items-center gap-1.5 text-xs text-fg-muted">
						<input type="checkbox" value={row.id} checked={ticked} onchange={onTick} />
						select
					</label>
				{/if}
				{#if row.remove}
					<button type="button" class="lt-remove rounded-md border border-danger/40 px-2 py-1 text-xs text-danger transition-colors hover:bg-danger/10 disabled:cursor-not-allowed disabled:opacity-50" aria-label="Delete {row.label}" disabled={locked || !row.ready} onclick={onRemove}>Delete</button>
				{/if}
			</span>
		{/if}
		{#if row.render.live}
			<div class="flex flex-col gap-1.5">
				<span class="text-sm text-fg">{row.render.text}</span>
				{#if row.render.progress !== null}
					<span
						class="h-1.5 overflow-hidden rounded bg-surface-3"
						role="progressbar"
						aria-label={row.render.text}
						aria-valuemin="0"
						aria-valuemax="100"
						aria-valuenow={row.render.progress}
					>
						<span class="block h-full bg-fg" style="width: {row.render.progress}%"></span>
					</span>
				{/if}
				<span class="text-xs text-fg-muted">A generation started on the graphics card stops the drawing.</span>
			</div>
		{:else if row.render.failed}
			<p class="text-sm text-danger">{row.render.text}</p>
		{/if}
	</div>
	<div class="flex min-w-0 flex-1 flex-col">
		{#if row.samples.length}
			<ul class="lt-samples flex flex-wrap gap-1.5">
				{#each row.samples as cell, index (index)}
					<SampleImage name={cell.name} {samples} caption={cell.caption} {onOpen} />
				{/each}
			</ul>
		{:else}
			<p class="rounded-md border border-dashed border-line-strong p-4 text-sm text-fg-muted">{row.empty}</p>
		{/if}
	</div>
</li>
