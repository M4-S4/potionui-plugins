<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import Panel from './Panel.svelte';
	import { ask, fail } from '../lib/browser.js';
	import { freedNote } from '../lib/cleanup.js';

	let { title, action, read, clean, describe, confirmation, compact = false } = $props();

	let estimate = $state.raw(null);
	let loadError = $state('');
	let freed = $state('');
	let busy = $state(false);

	onMount(load);

	async function load() {
		const result = await read();
		if (result.ok) estimate = describe(result.data);
		loadError = result.ok ? '' : result.error.message;
	}

	async function run() {
		if (!(await ask(confirmation(estimate.size)))) return;
		busy = true;
		const result = await clean();
		busy = false;
		if (!result.ok) return fail(result.error);
		freed = freedNote(result.data);
		load();
	}
</script>

{#snippet button()}
	<ActionButton variant="danger" disabled={busy || !estimate?.ready} onclick={run}>{action}</ActionButton>
{/snippet}

{#if compact}
	<div class="flex flex-wrap items-center gap-2">
		{#if loadError}
			<LoadFailure text={loadError} onRetry={load} />
		{:else if estimate}
			<span class="text-xs text-fg-muted">{freed || estimate.text}</span>
		{/if}
		{@render button()}
	</div>
{:else}
	<Panel {title} gap="gap-2" actions={button}>
		{#if loadError}
			<LoadFailure text={loadError} onRetry={load} />
		{:else if estimate}
			<p class="text-sm text-fg-muted">{estimate.text}</p>
		{/if}
		{#if freed}
			<Notice tone="success" text={freed} />
		{/if}
	</Panel>
{/if}
