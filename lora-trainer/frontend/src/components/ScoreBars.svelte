<script>
	import { pickerOptions, scoreBars } from '../lib/checkpoints.js';

	let { data, picked, onpick } = $props();

	const HEIGHT = 48;

	const bars = $derived(scoreBars(data, HEIGHT));
	const caption = $derived(pickerOptions(data).find((option) => option.id === picked)?.text ?? '');
</script>

{#if bars.length}
	<div class="flex flex-col gap-1">
		<span class="text-xs text-fg-muted">Likeness by step</span>
		<div class="flex items-end gap-1.5" role="group" aria-label="Likeness score by step">
			{#each bars as bar (bar.id)}
				<button
					type="button"
					class="flex flex-col items-center gap-0.5 rounded-sm px-0.5 pt-0.5 text-[10px] leading-none {bar.id === picked ? 'lt-picked text-fg' : 'text-fg-muted'}"
					title={bar.title}
					aria-label={bar.title}
					aria-pressed={bar.id === picked}
					onclick={() => onpick(bar.id)}
				>
					<span class="relative block w-6 rounded-sm bg-surface-3" style="height: {HEIGHT}px">
						<span class="absolute inset-x-0 bottom-0 block rounded-sm {bar.best ? 'bg-success' : bar.merged ? 'bg-accent' : 'bg-fg-subtle'}" style="height: {bar.fill}px"></span>
						{#if bar.band}
							<span class="lt-band absolute inset-x-0.5 block" style="bottom: {bar.band.bottom}px; height: {bar.band.height}px"></span>
						{/if}
					</span>
					{bar.label}
				</button>
			{/each}
		</div>
		<span class="text-xs text-fg">{caption}</span>
	</div>
{/if}
