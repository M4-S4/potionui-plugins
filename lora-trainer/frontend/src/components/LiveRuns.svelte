<script>
	import { isEngaged, runSummary, stepShare, waitText } from '../lib/runs.js';
	import { runStages, timeLeftText } from '../lib/stages.js';
	import { openRun } from '../lib/view.js';

	let { runs, feeds, onOpen } = $props();

	const SECOND = 1000;
	let now = $state(Date.now() / SECOND);

	$effect(() => {
		const clock = setInterval(() => (now = Date.now() / SECOND), SECOND);
		return () => clearInterval(clock);
	});

	const shown = $derived(
		[...runs]
			.sort((left, right) => Number(isEngaged(right)) - Number(isEngaged(left)) || (left.queue_position ?? 0) - (right.queue_position ?? 0))
			.map((run) => ({
				run,
				summary: runSummary(run),
				percent: Math.round(stepShare(run) * 100),
				left: feeds[run.id] ? timeLeftText(runStages(feeds[run.id].session, run.config, now, true)) : ''
			}))
	);
</script>

{#if shown.length}
	<section class="flex flex-col gap-3">
		<h2 class="text-lg font-semibold text-fg">In progress</h2>
		<ul class="flex flex-col gap-3">
			{#each shown as { run, summary, percent, left } (run.id)}
				<li>
					<button type="button" class="flex w-full flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4 text-left hover:border-line-hover" onclick={() => onOpen(openRun(run))}>
						<span class="flex w-full flex-wrap items-baseline gap-x-3 gap-y-1">
							<span class="font-medium text-fg">{summary.dataset || 'A removed dataset'}</span>
							<span class="text-sm text-fg-muted">{summary.intent || summary.state}</span>
							<span class="ml-auto text-sm text-fg">{summary.queue || summary.step}</span>
						</span>
						{#if percent || isEngaged(run)}
							<span class="h-2 w-full overflow-hidden rounded-full bg-surface-3" aria-hidden="true">
								<span class="block h-full rounded-full bg-accent" style="width: {percent}%"></span>
							</span>
						{/if}
						{#if left}<span class="text-sm text-fg-muted">{left}</span>{/if}
						{#if summary.wait}<span class="text-sm text-fg-muted">{waitText(summary.wait, (date) => date.toLocaleString())}</span>{/if}
						{#if summary.cause}<span class="text-sm text-warning">{summary.cause}</span>{/if}
					</button>
				</li>
			{/each}
		</ul>
	</section>
{/if}
