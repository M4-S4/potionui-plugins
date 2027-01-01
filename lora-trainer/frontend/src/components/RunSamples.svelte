<script>
	import Panel from './Panel.svelte';
	import SampleImage from './SampleImage.svelte';
	import { sampleGroups } from '../lib/events.js';

	let { drawn, samples, onOpen } = $props();

	const groups = $derived(sampleGroups(drawn));
</script>

<Panel title="Samples">
	{#each groups as group (group.step)}
		<div class="flex flex-col gap-2">
			<h3 class="text-sm font-medium text-fg">Step {group.step}</h3>
			<ul class="grid grid-cols-2 gap-2 sm:grid-cols-4">
				{#each group.names as name (name)}
					<SampleImage {name} {samples} {onOpen} />
				{/each}
				{#each group.free as entry (entry.name)}
					<SampleImage name={entry.name} {samples} caption={entry.prompt} {onOpen} />
				{/each}
			</ul>
		</div>
	{:else}
		<p class="text-sm text-fg-muted">No sample yet. Samples are drawn while the run trains.</p>
	{/each}
</Panel>
