<script>
	import Tabs from './Tabs.svelte';
	import { runView } from '../lib/view.js';

	let { tabs, tab, disabled = false, live, viewedId = null, notice = undefined, crumbs, onTab, onOpenRun, children } = $props();

	const elsewhere = $derived(live.shown.filter(({ run }) => run.id !== viewedId));
	const first = $derived(elsewhere[0]);
	const name = $derived(first?.summary.dataset || 'A removed dataset');
	const progress = $derived(first?.summary.queue || first?.summary.step);
	const others = $derived(elsewhere.length - 1);
</script>

<div class="flex shrink-0 flex-col border-b border-line bg-canvas lg:h-14 lg:flex-row lg:items-center lg:gap-2 lg:px-2">
	<div class="flex h-12 items-center gap-2 px-2 lg:contents">
		{@render crumbs()}
		{#if first}
			<button type="button" class="ml-auto flex min-w-0 shrink items-center gap-2 rounded-md border border-line-strong bg-surface-2 px-2.5 py-1.5 text-sm text-fg hover:border-line-hover lg:order-last" aria-label="Open the training of {name}: {progress}" onclick={() => onOpenRun(runView(first.run.id, first.run.dataset_id))}>
				<span class="h-2 w-2 shrink-0 animate-pulse rounded-full bg-signal" aria-hidden="true"></span>
				<span class="hidden truncate md:inline">{name}</span>
				<span class="hidden truncate text-fg-muted sm:inline">{progress}</span>
				{#if others}<span class="shrink-0 text-fg-subtle">+{others}</span>{/if}
			</button>
		{/if}
	</div>
	<span class="hidden text-lg text-fg-subtle lg:inline" aria-hidden="true">›</span>
	<Tabs {tabs} current={tab} {disabled} label="Parts of the dataset" onChoose={onTab} />
</div>
{@render notice?.()}
{@render children()}
