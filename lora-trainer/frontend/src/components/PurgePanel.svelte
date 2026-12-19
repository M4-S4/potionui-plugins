<script>
	import { onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import { getPurge, purgeRun } from '../lib/client.js';
	import { confirm, toast } from '../lib/host.js';
	import { freedNote, purgeConfirm, purgeEstimate } from '../lib/result.js';

	let { api, run, compact = false } = $props();

	let estimate = $state.raw(null);
	let loadError = $state('');
	let freed = $state('');
	let busy = $state(false);

	const host = () => window.__potionui;

	onMount(load);

	async function load() {
		const result = await getPurge(api, run.id);
		if (result.ok) estimate = purgeEstimate(result.data);
		loadError = result.ok ? '' : result.error.message;
	}

	async function purge() {
		if (!(await confirm(host(), purgeConfirm(run, estimate.size)))) return;
		busy = true;
		const result = await purgeRun(api, run.id);
		busy = false;
		if (!result.ok) return toast(host(), 'error', result.error.message);
		freed = freedNote(result.data);
		load();
	}
</script>

{#if compact}
	<div class="flex flex-wrap items-center gap-2">
		{#if loadError}
			<LoadFailure text={loadError} onRetry={load} />
		{:else if estimate}
			<span class="text-xs text-fg-muted">{freed || estimate.text}</span>
		{/if}
		<ActionButton variant="danger" disabled={busy || !estimate?.ready} onclick={purge}>Clean up</ActionButton>
	</div>
{:else}
<section class="flex flex-col gap-2 rounded-lg border border-line bg-surface-1 p-4">
	<div class="flex flex-wrap items-center gap-2">
		<h2 class="mr-auto text-md font-semibold text-fg">Clean up</h2>
		<ActionButton variant="danger" disabled={busy || !estimate?.ready} onclick={purge}>Clean up</ActionButton>
	</div>
	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if estimate}
		<p class="text-sm text-fg-muted">{estimate.text}</p>
	{/if}
	{#if freed}
		<Notice tone="success" text={freed} />
	{/if}
</section>
{/if}
