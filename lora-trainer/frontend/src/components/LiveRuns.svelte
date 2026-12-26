<script>
	import Block from './Block.svelte';
	import { isEngaged, waitText } from '../lib/runs.js';
	import { runView } from '../lib/view.js';

	let { shown, onOpen } = $props();
</script>

{#if shown.length}
	<Block title="In progress" plain>
		<ul class="flex flex-col gap-2">
			{#each shown as { run, summary, percent, left } (run.id)}
				<li>
					<button type="button" class="flex w-full flex-col gap-2 rounded-lg border border-line-strong bg-surface-2 p-3 text-left hover:border-line-hover" onclick={() => onOpen(runView(run.id, run.dataset_id))}>
						<span class="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1">
							<span class="font-medium text-fg">{summary.dataset || 'A removed dataset'}</span>
							<span class="text-sm text-fg-muted">{summary.intent || summary.state}</span>
							<span class="ml-auto text-sm text-fg">{summary.queue || summary.step}</span>
						</span>
						{#if percent || isEngaged(run)}
							<span class="h-1.5 w-full overflow-hidden rounded-full bg-surface-3" aria-hidden="true">
								<span class="block h-full rounded-full bg-signal" style="width: {percent}%"></span>
							</span>
						{/if}
						{#if left}<span class="text-sm text-fg-muted">{left}</span>{/if}
						{#if summary.wait}<span class="text-sm text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</span>{/if}
						{#if summary.cause}<span class="text-sm text-warning">{summary.cause}</span>{/if}
					</button>
				</li>
			{/each}
		</ul>
	</Block>
{/if}
