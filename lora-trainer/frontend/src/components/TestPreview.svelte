<script>
	import { getGeneration } from '../lib/client.js';
	import { testImage, testView } from '../lib/loadTest.js';

	let { api, run } = $props();

	let image = $state.raw(null);

	const view = $derived(testView(run));
	const wanted = $derived(view?.completed ? view.generationId : null);

	$effect(() => {
		const id = wanted;
		image = null;
		if (!id) return;
		let current = true;
		getGeneration(api, id).then((result) => {
			if (current && result.ok) image = testImage(result.data);
		});
		return () => {
			current = false;
		};
	});
</script>

{#if view}
	<div class="flex min-w-0 items-center gap-3">
		{#if image}
			<a href={image.href} target="_blank" rel="noopener noreferrer" class="block h-24 w-24 shrink-0 overflow-hidden rounded-md border border-line bg-surface-3" title="Open the test image">
				<img src={image.src} alt={view.title} class="h-full w-full object-cover" />
			</a>
		{:else}
			<span class="block h-24 w-24 shrink-0 rounded-md border border-dashed border-line-strong bg-surface-3" aria-hidden="true"></span>
		{/if}
		<div class="flex min-w-0 flex-col gap-0.5">
			<span class="text-sm font-medium text-fg">{view.title}</span>
			<span class="text-xs text-fg-muted">{view.text}</span>
		</div>
	</div>
{/if}
