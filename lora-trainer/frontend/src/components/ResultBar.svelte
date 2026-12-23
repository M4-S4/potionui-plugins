<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';
	import PurgePanel from './PurgePanel.svelte';
	import TestPreview from './TestPreview.svelte';
	import { FIELD, FIELD_ERROR, LABEL } from './field.js';
	import { EXPORT, exportReady, exportTitle, nameHint } from '../lib/export.js';
	import { testAction } from '../lib/loadTest.js';
	import { mergeLabel, mergeReady, mergeShown } from '../lib/merge.js';

	let { api, run, actions, picked, name = $bindable(), ticked, busy, scoring, refusal, onExport, onTest, onMerge } = $props();

	const trial = $derived(testAction(run, picked, name));
	const hint = $derived(nameHint(name));
	const locked = $derived(busy || scoring);
</script>

<div class="lt-sticky flex flex-col gap-2 rounded-lg border border-line-strong bg-surface-1 p-3">
	<div class="flex flex-wrap items-start gap-3">
		<div class="flex min-w-0 flex-1 flex-col gap-2">
			<h2 class="truncate text-sm font-medium text-fg">{exportTitle(run, picked)}</h2>
			{#if actions.export}
				<div class="flex flex-wrap items-end gap-3">
					<label class="{LABEL} lt-name">
						Name
						<input class={FIELD} bind:value={name} autocomplete="off" spellcheck="false" />
					</label>
					<span class="lt-button"><ActionButton variant="primary" disabled={locked || !exportReady(run, picked, name)} onclick={onExport}>{EXPORT}</ActionButton></span>
					<span class="lt-button"><ActionButton disabled={locked || !trial.ready} onclick={() => onTest(trial.exportFirst)}>{trial.label}</ActionButton></span>
				</div>
			{/if}
		</div>
		<div class="lt-test">
			<TestPreview {api} {run} />
		</div>
	</div>
	{#if actions.export || actions.purge}
		<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
			<span class="mr-auto {hint.error ? FIELD_ERROR : 'text-xs text-fg-subtle'}">{actions.export ? hint.text : ''}</span>
			{#if actions.export && mergeShown(run, ticked)}
				<span class="text-xs text-fg-muted">Average the ticked steps with equal weights. The merge appears in the list without samples: draw them to see and score it.</span>
				<ActionButton disabled={busy || !mergeReady(run, ticked)} onclick={onMerge}>{mergeLabel(run, ticked)}</ActionButton>
			{/if}
			{#if actions.purge}
				<PurgePanel {api} {run} compact />
			{/if}
		</div>
	{/if}
	{#if refusal}
		<Notice tone="danger" text={refusal} />
	{/if}
</div>
