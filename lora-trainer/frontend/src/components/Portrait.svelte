<script>
	import ActionButton from './ActionButton.svelte';
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';
	import { nextShown, shownStep } from '../lib/portrait.js';

	let { steps, samples, choices, chosen, live, onChoose, onOpen } = $props();

	const FRAME_MS = 1400;

	let picked = $state(null);
	let playing = $state(false);
	const shown = $derived(shownStep(steps, picked));
	const drawn = $derived(steps.filter(({ name }) => name));

	$effect(() => {
		if (!playing) return;
		const following = nextShown(steps, shown?.step);
		let frame = 0;
		const timer = setTimeout(() => (frame = requestAnimationFrame(advance)), FRAME_MS);
		function advance() {
			if (following) picked = following.step;
			else {
				playing = false;
				picked = null;
			}
		}
		return () => {
			clearTimeout(timer);
			cancelAnimationFrame(frame);
		};
	});

	function play() {
		picked = drawn[0].step;
		playing = true;
	}

	function pick(step) {
		playing = false;
		picked = step === drawn.at(-1).step ? null : step;
	}
</script>

<div class="flex min-w-0 flex-col gap-3">
	<div class="relative aspect-square w-full overflow-hidden rounded-lg border border-line bg-surface-2">
		{#each drawn as { step, name } (name)}
			<div class="lt-reveal absolute inset-0 {step <= (shown?.step ?? 0) ? 'opacity-100' : 'opacity-0'}" aria-hidden={step !== shown?.step}>
				<LoadedImage images={samples} source={name} alt="Sample at step {step}" lazy={false} />
			</div>
		{:else}
			<p class="flex h-full items-center justify-center p-8 text-center text-sm text-fg-muted">{live ? 'The portrait appears with the first samples, then gets closer round after round.' : 'No sample was drawn during this training.'}</p>
		{/each}
		{#if shown}
			<button type="button" class="lt-open group absolute inset-0 cursor-zoom-in" aria-label="Enlarge the sample of step {shown.step}" onclick={() => onOpen(shown.name)}>
				<span class="lt-open-mark absolute right-3 top-3 rounded bg-scrim/70 p-1 text-scrim-on group-hover:opacity-100 group-focus-visible:opacity-100"><Icon name="zoom" /></span>
			</button>
			<span class="pointer-events-none absolute left-3 top-3 rounded bg-scrim/70 px-2 py-1 font-mono text-xs text-scrim-on">Step {shown.step}</span>
		{/if}
	</div>
	<div class="flex flex-wrap items-center gap-2">
		{#if choices.length > 1}
			{#each choices as choice (choice.id)}
				<button type="button" class="rounded-md border px-2 py-1 text-xs {choice.id === chosen ? 'border-signal bg-signal/10 text-signal' : 'border-line-strong text-fg-muted hover:text-fg'}" title={choice.prompt} aria-pressed={choice.id === chosen} onclick={() => onChoose(choice.id)}>{choice.label}</button>
			{/each}
		{/if}
		{#if drawn.length > 1}<span class="ml-auto"><ActionButton disabled={playing} onclick={play}><Icon name="play" size="h-3 w-3" />Replay</ActionButton></span>{/if}
	</div>
	{#if steps.length}
		<ol class="flex gap-2 overflow-x-auto pb-1" aria-label="Steps of the samples">
			{#each steps as { step, name } (step)}
				<li class="w-16 shrink-0">
					<button type="button" class="flex w-full flex-col items-center gap-1 text-xs {step === shown?.step ? 'text-fg' : 'text-fg-muted'}" disabled={!name} aria-pressed={step === shown?.step} aria-label="Show step {step}" onclick={() => pick(step)}>
						<span class="flex h-16 w-16 items-center justify-center overflow-hidden rounded border {step === shown?.step ? 'border-signal ring-1 ring-signal' : name ? 'border-line-strong' : 'border-dashed border-line-strong'}">
							{#if name}<LoadedImage images={samples} source={name} alt="" lazy={false} />{/if}
						</span>
						<span class="font-mono">{step}</span>
					</button>
				</li>
			{/each}
		</ol>
	{/if}
</div>
