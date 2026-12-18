<script>
	import { likenessCurve } from '../lib/result.js';

	let { data } = $props();

	const WIDTH = 600;
	const HEIGHT = 120;
	const DOT = 8;
	const BEST_DOT = 14;

	const curve = $derived(likenessCurve(data, WIDTH, HEIGHT));
</script>

{#if curve.best}
	<figure class="flex flex-col gap-1">
		<svg viewBox="0 0 {WIDTH} {HEIGHT}" preserveAspectRatio="none" class="h-32 w-full overflow-visible text-accent" role="img" aria-label="Identity score by step">
			<path d={curve.path} fill="none" stroke="currentColor" stroke-width="2" vector-effect="non-scaling-stroke" />
			{#each curve.points as point (point.step)}
				<line
					x1={point.x}
					y1={point.y}
					x2={point.x}
					y2={point.y}
					stroke="currentColor"
					stroke-width={point.best ? BEST_DOT : DOT}
					stroke-linecap="round"
					vector-effect="non-scaling-stroke"
					class={point.best ? 'text-success' : ''}
				>
					<title>Step {point.step} · identity {point.score}</title>
				</line>
			{/each}
		</svg>
		<figcaption class="flex justify-between text-xs text-fg-muted">
			<span>Step {curve.points[0].step}</span>
			<span class="font-medium text-success">Highest: step {curve.best.step} · {curve.best.score}</span>
			<span>Step {curve.points.at(-1).step}</span>
		</figcaption>
	</figure>
{/if}
