<script>
	import { onDestroy, onMount } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import Notice from './Notice.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import SampleImage from './SampleImage.svelte';
	import Thumbnail from './Thumbnail.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { computeScores, exportRun, getResult, getSample, startLoadTest } from '../lib/client.js';
	import { homeCheckpoints, previewRow } from '../lib/finished.js';
	import { toast } from '../lib/host.js';
	import { createSampleImages } from '../lib/media.js';
	import { createPoller } from '../lib/poller.js';
	import { LOAD_TEST_POLL_MS, anotherExportNote, exportName, exportNotes, exportReady, loadTestState } from '../lib/result.js';
	import { resultView } from '../lib/view.js';

	let { api, card, thumbnails, onOpen, onChanged } = $props();

	let result = $state.raw(null);
	let loadError = $state('');
	let chosen = $state(null);
	let name = $state('');
	let refusal = $state('');
	let busy = $state(false);

	const samples = createSampleImages((sample) => getSample(api, card.id, sample), {
		create: (blob) => URL.createObjectURL(blob),
		revoke: (url) => URL.revokeObjectURL(url)
	});
	const poller = createPoller(followTest, { set: (callback, delay) => setTimeout(callback, delay), clear: (id) => clearTimeout(id) }, LOAD_TEST_POLL_MS);
	const host = () => window.__potionui;
	const listed = $derived(result ? homeCheckpoints(result) : null);
	const preview = $derived(result ? previewRow(result, chosen) : null);
	const typed = $derived(exportName(name));
	const test = $derived(loadTestState(result?.load_test));
	const prompts = $derived(result?.config?.samples?.prompts ?? []);

	onMount(load);

	onDestroy(() => {
		poller.close();
		samples.release();
	});

	async function load() {
		const found = card.toExport ? await computeScores(api, card.id) : await getResult(api, card.id);
		if (poller.closed()) return;
		if (found.ok) result = found.data;
		loadError = found.ok ? '' : found.error.message;
		if (test.live) poller.poll();
	}

	async function followTest() {
		const found = await getResult(api, card.id);
		if (poller.closed()) return false;
		if (found.ok) result = found.data;
		return loadTestState(result?.load_test).live;
	}

	async function exportChoice() {
		busy = true;
		refusal = '';
		const answer = await exportRun(api, card.id, chosen, name);
		busy = false;
		if (!answer.ok) {
			refusal = answer.error.message;
			return;
		}
		onChanged();
	}

	async function tryLoRA() {
		busy = true;
		const answer = await startLoadTest(api, card.id);
		busy = false;
		if (!answer.ok) return toast(host(), 'error', answer.error.message);
		result = { ...result, load_test: answer.data };
		poller.poll();
	}
</script>

<article class="flex flex-col gap-4 rounded-lg border border-line bg-surface-1 p-4">
	<div class="flex flex-wrap items-center gap-3">
		{#if card.cover}
			<Thumbnail {thumbnails} source={card.cover} label="" size="h-14 w-14" />
		{/if}
		<div class="flex min-w-0 flex-1 flex-col">
			<h2 class="truncate font-semibold text-fg">{card.title}</h2>
			{#if card.subtitle}<span class="text-xs text-fg-muted">{card.subtitle}</span>{/if}
			{#if card.when.date}<span class="text-xs text-fg-subtle">{card.when.label} {card.when.date.toLocaleString()}</span>{/if}
		</div>
		<span class="rounded-full bg-surface-3 px-2.5 py-0.5 text-xs {card.exported ? 'text-success' : 'text-warning'}">{card.badge}</span>
		<ActionButton onclick={() => onOpen(resultView(card.id))}>Open the full result</ActionButton>
	</div>

	{#if loadError}
		<LoadFailure text={loadError} onRetry={load} />
	{:else if !result}
		<p class="text-sm text-fg-muted">{card.toExport ? 'Scoring the checkpoints…' : 'Loading…'}</p>
	{:else if card.toExport}
		<div class="flex flex-wrap gap-6">
			<fieldset class="flex min-w-0 flex-[1_1_420px] flex-col gap-2">
				<legend class="mb-2 text-xs uppercase tracking-wide text-fg-subtle">1 · Checkpoint</legend>
				{#each listed.rows as row (row.id)}
					<label class="flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 {chosen === row.id ? 'border-fg bg-surface-2' : 'border-line hover:border-line-hover'}">
						<input type="radio" name="checkpoint-{card.id}" value={row.id} bind:group={chosen} />
						<span class="flex min-w-0 flex-1 flex-col">
							<span class="font-medium text-fg">{row.title}</span>
							{#if row.detail}<span class="text-xs {row.best ? 'text-success' : 'text-fg-muted'}">{row.detail}</span>{/if}
						</span>
						<span class="h-1.5 w-16 overflow-hidden rounded bg-surface-3" aria-hidden="true">
							<span class="block h-full {row.best ? 'bg-success' : 'bg-fg-subtle'}" style="width: {row.width}%"></span>
						</span>
						<span class="w-16 text-right font-mono text-xs text-fg">{row.score}</span>
					</label>
				{:else}
					<p class="text-sm text-fg-muted">This run saved no checkpoint, so there is nothing to export.</p>
				{/each}
				{#if listed.hidden}
					<p class="text-xs text-fg-subtle">{listed.hidden} older checkpoints are in the full result.</p>
				{/if}
			</fieldset>

			{#if preview}
				<div class="flex min-w-0 flex-[1_1_320px] flex-col gap-2">
					<h3 class="text-xs uppercase tracking-wide text-fg-subtle">Samples of {preview.title}</h3>
					{#if preview.merged}
						<p class="rounded-md border border-dashed border-line-strong p-4 text-sm text-fg-muted">No samples for the merged checkpoint. Export it, then test it to see it.</p>
					{:else}
						<ul class="grid grid-cols-2 gap-2">
							{#each preview.cells as cell, index (index)}
								{#if cell}
									<SampleImage name={cell} {samples} caption={prompts[index] ?? ''} />
								{/if}
							{/each}
						</ul>
					{/if}
				</div>
			{/if}
		</div>

		<div class="flex flex-wrap items-end gap-3 border-t border-line pt-4">
			<label class="{LABEL} max-w-sm flex-1">
				2 · Name
				<input class={FIELD} bind:value={name} autocomplete="off" spellcheck="false" />
				{#if name && typed.error}
					<span class={FIELD_ERROR}>{typed.error}</span>
				{:else if !typed.error}
					<span class="text-xs text-fg-subtle">The file name starts with {typed.name}.</span>
				{/if}
			</label>
			<ActionButton variant="primary" disabled={busy || !exportReady(result, chosen, name)} onclick={exportChoice}>3 · Export</ActionButton>
		</div>
		{#if refusal}
			<Notice tone="danger" text={refusal} />
		{/if}
	{:else}
		<div class="grid gap-3 md:grid-cols-3">
			<section class="flex flex-col gap-1 rounded-md bg-surface-2 p-3">
				<h3 class="text-xs text-fg-subtle">File</h3>
				{#each exportNotes(result) as line (line)}
					<p class="text-sm text-fg">{line}</p>
				{/each}
				{#if anotherExportNote(result)}<p class="text-xs text-fg-subtle">{anotherExportNote(result)}</p>{/if}
			</section>
			<section class="flex flex-col items-start gap-2 rounded-md bg-surface-2 p-3">
				<h3 class="text-xs text-fg-subtle">Test</h3>
				{#if test.text}<p class="text-sm text-fg">{test.text}</p>{/if}
				{#if test.action}
					<ActionButton disabled={busy} onclick={tryLoRA}>{test.action}</ActionButton>
				{/if}
				<p class="text-xs text-fg-subtle">The test generation appears in the history of the app.</p>
			</section>
			<PurgePanel {api} run={result} />
		</div>
	{/if}
</article>
