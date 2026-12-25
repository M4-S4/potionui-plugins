<script>
	import { formatDuration } from '../lib/format.js';
	import { timeLeftText } from '../lib/stages.js';

	let { plan } = $props();

	const STATES = {
		done: { text: 'Done', tone: 'text-success' },
		active: { text: 'In progress', tone: 'text-accent' },
		waiting: { text: 'Waiting', tone: 'text-fg-subtle' },
		stopped: { text: 'Stopped', tone: 'text-warning' }
	};

	const summary = $derived(timeLeftText(plan));
</script>

<section class="flex flex-col gap-3 rounded-lg border border-line bg-surface-1 p-4">
	<div class="flex flex-wrap items-baseline justify-between gap-2">
		<h2 class="text-md font-semibold text-fg">Stages</h2>
		{#if summary}<p class="text-sm text-fg-muted">{summary}</p>{/if}
	</div>
	<ol class="flex flex-col gap-2">
		{#each plan.stages as stage (stage.key)}
			<li class="flex flex-col gap-1">
				<div class="flex items-baseline gap-3 text-sm">
					<span class="w-16 shrink-0 text-xs {STATES[stage.state].tone}">{STATES[stage.state].text}</span>
					<span class="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3">
						<span class={stage.state === 'waiting' ? 'text-fg-muted' : 'font-medium text-fg'}>{stage.label}</span>
						{#if stage.detail}<span class="text-fg-muted">{stage.detail}</span>{/if}
					</span>
					{#if stage.state === 'active' && stage.left}<span class="shrink-0 font-mono text-xs text-fg-muted">{formatDuration(stage.left)} left</span>{/if}
				</div>
				{#if stage.state === 'active'}
					<div class="h-1.5 overflow-hidden rounded-full bg-surface-3">
						{#if stage.fraction !== null}
							<div class="h-full rounded-full bg-accent" style="width: {Math.round(stage.fraction * 100)}%"></div>
						{:else}
							<div class="h-full w-1/3 animate-pulse rounded-full bg-accent"></div>
						{/if}
					</div>
				{/if}
			</li>
		{/each}
	</ol>
</section>
