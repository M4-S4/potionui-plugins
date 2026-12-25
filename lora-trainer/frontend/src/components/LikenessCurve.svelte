<script>
	import { likenessCurve, likenessNote } from '../lib/portrait.js';

	let { found, total, live } = $props();

	const WIDTH = 600;
	const HEIGHT = 120;

	const curve = $derived(likenessCurve(found.scores, total, WIDTH, HEIGHT));
	const last = $derived(curve.points.at(-1));
</script>

<div class="flex items-baseline gap-2">
	<h2 class="text-md font-semibold text-fg">Likeness</h2>
	{#if last}<span class="ml-auto font-mono text-lg font-semibold text-fg">{last.text}</span>{/if}
</div>
{#if curve.points.length}
	<div class="relative h-28">
		<svg viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="none" class="h-full w-full overflow-visible text-signal" role="img" aria-label="Likeness by step: {curve.points.map(({ step, text }) => `${text} at step ${step}`).join(', ')}">
			<path d={curve.path} fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke" />
		</svg>
		{#each curve.points as { step, x, y, text } (step)}
			<span class="absolute h-2.5 w-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface-1 bg-signal" style="left: {(x / WIDTH) * 100}%; top: {(y / HEIGHT) * 100}%" title="Step {step}: {text}"></span>
		{/each}
	</div>
{/if}
<p class="text-xs text-fg-muted">{likenessNote(found, live)}</p>
