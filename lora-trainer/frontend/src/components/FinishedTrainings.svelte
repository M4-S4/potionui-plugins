<script>
	import { untrack } from 'svelte';
	import ActionButton from './ActionButton.svelte';
	import FinishedCard from './FinishedCard.svelte';
	import LoadFailure from './LoadFailure.svelte';
	import { listFinished } from '../lib/client.js';
	import { readFinished, showAllLabel } from '../lib/finished.js';

	let { api, datasetId, count, onOpen } = $props();

	let finished = $state.raw(readFinished(null));
	let everything = $state(false);
	let loadError = $state('');

	$effect(() => {
		if (count) untrack(load);
	});

	async function load() {
		const result = await listFinished(api, datasetId, everything);
		if (result.ok) finished = readFinished(result.data);
		loadError = result.ok ? '' : result.error.message;
	}

	function showAll() {
		everything = true;
		load();
	}
</script>

{#if loadError}
	<LoadFailure text={loadError} onRetry={load} />
{:else if finished.runs.length}
	<section class="flex flex-col gap-4">
		<div class="flex flex-wrap items-center gap-3">
			<h2 class="mr-auto text-lg font-semibold text-fg">Finished trainings</h2>
			<span class="text-xs text-fg-subtle">Choose a checkpoint, name the LoRA, export it.</span>
		</div>
		{#each finished.runs as card (`${card.id}-${card.run.state}`)}
			<FinishedCard {api} {card} {onOpen} onChanged={load} />
		{/each}
		{#if finished.more && !everything}
			<div>
				<ActionButton onclick={showAll}>{showAllLabel(finished.more)}</ActionButton>
			</div>
		{/if}
	</section>
{/if}
