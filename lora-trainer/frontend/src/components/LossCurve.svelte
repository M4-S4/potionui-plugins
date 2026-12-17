<script>
	import { lossPath } from '../lib/events.js';

	let { points } = $props();

	const WIDTH = 600;
	const HEIGHT = 160;

	const path = $derived(lossPath(points, WIDTH, HEIGHT));
</script>

{#if path}
	<svg viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="none" class="h-40 w-full overflow-visible text-accent" role="img" aria-label="Loss curve">
		<path d={path} fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke" />
	</svg>
{:else}
	<p class="text-sm text-fg-muted">The loss curve appears once training has started.</p>
{/if}
