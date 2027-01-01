<script>
	import ActionButton from './ActionButton.svelte';
	import Icon from './Icon.svelte';
	import LoadedImage from './LoadedImage.svelte';
	import ZoomStage from './ZoomStage.svelte';
	import { NO_SCORE, HIGHEST } from '../lib/checkpoints.js';
	import { across, beside, locate, twins } from '../lib/viewer.js';
	import { FITTED } from '../lib/zoom.js';

	let { rounds, images, name = $bindable(), picked = null, onChoose = undefined } = $props();

	const STEP = 1.4;
	const ROUND = 'absolute top-1/2 z-10 -mt-[22px] flex h-11 w-11 items-center justify-center rounded-full border border-line-strong bg-surface-1 text-fg hover:border-line-hover';
	const KEY = 'rounded border border-line-strong px-1 font-mono text-fg-muted';

	let dialog = $state(null);
	let stage = $state(null);
	let view = $state.raw(FITTED);
	let file = $state.raw({ src: null, missing: false });

	const found = $derived(locate(rounds, name));
	const same = $derived(twins(rounds, name));
	const cells = $derived(found?.round.cells ?? []);
	const scored = $derived(rounds.some(({ score }) => score));
	const alone = $derived(cells.length < 2 && same.length < 2 && !found?.cell.prompt);
	const place = $derived(found ? cells.indexOf(found.cell) + 1 : 0);

	$effect(() => {
		let current = true;
		images.source(name).then((src) => {
			if (current) file = { src, missing: !src };
		});
		return () => {
			current = false;
		};
	});

	$effect(() => {
		dialog.showModal();
	});

	$effect(() => {
		if (same.length) dialog.querySelector('[data-lt-current]')?.scrollIntoView({ block: 'nearest', inline: 'nearest' });
	});

	const close = () => dialog.close();

	function aside(wanted) {
		if (wanted === name) return;
		name = wanted;
		view = FITTED;
	}

	const turn = (delta) => aside(beside(rounds, name, delta));
	const KEYS = {
		ArrowLeft: () => turn(-1),
		ArrowRight: () => turn(1),
		ArrowUp: () => (name = across(rounds, name, -1)),
		ArrowDown: () => (name = across(rounds, name, 1)),
		'+': () => stage.zoomBy(STEP),
		'-': () => stage.zoomBy(1 / STEP)
	};

	function press(event) {
		event.stopPropagation();
		if (event.ctrlKey || event.metaKey || event.altKey || !Object.hasOwn(KEYS, event.key)) return;
		event.preventDefault();
		KEYS[event.key]();
	}
</script>

<dialog bind:this={dialog} class="lt-viewer bg-canvas text-fg {alone ? 'lt-viewer-alone' : ''}" aria-label="Sample" onkeydown={press} onclose={() => (name = null)}>
	{#if found}
		<ZoomStage bind:this={stage} bind:view src={file.src} missing={file.missing} alt="{found.round.label}, {found.cell.prompt}" onOutside={close} onSwipe={turn}>
			{#if cells.length > 1}
				<button type="button" class="{ROUND} left-3" aria-label="Previous sample" onclick={() => turn(-1)}><Icon name="back" /></button>
				<button type="button" class="{ROUND} right-3" aria-label="Next sample" onclick={() => turn(1)}><Icon name="forward" /></button>
			{/if}
		</ZoomStage>
		<aside class="lt-viewer-side flex min-w-0 flex-col gap-4 border-line-strong bg-surface-1 p-3">
			<header class="flex items-center gap-2">
				<p class="min-w-0 flex-1 truncate font-medium">{found.round.label}{#if found.round.score}<span class="ml-2 font-mono text-sm {found.round.best ? 'text-success' : 'text-fg-muted'}">{found.round.score} {found.round.margin}</span>{/if}</p>
				<button type="button" class="flex h-10 w-10 shrink-0 items-center justify-center rounded-md border border-line-strong bg-surface-2 hover:border-line-hover" aria-label="Close" onclick={close}><Icon name="close" /></button>
			</header>
			{#if !alone}
				<section class="flex flex-col gap-2" aria-label="Samples of this checkpoint">
					{#if cells.length > 1}
						<div class="grid max-h-32 shrink-0 grid-cols-4 gap-1.5 overflow-y-auto">
							{#each cells as cell, index (cell.name)}
								<button type="button" class="min-h-9 rounded-md border text-sm {cell === found.cell ? 'border-signal bg-signal/10 text-signal' : 'border-line-strong bg-surface-2 hover:border-line-hover'}" aria-label="Sample {index + 1}" aria-pressed={cell === found.cell} title={cell.prompt} onclick={() => aside(cell.name)}>{index + 1}</button>
							{/each}
						</div>
					{/if}
					<p class="lt-viewer-prompt text-sm text-fg-muted">{found.cell.prompt}</p>
					{#if found.cell.score}<p class="text-xs text-fg-muted">Score of sample {place}: <span class="font-mono text-fg">{found.cell.score}</span></p>{/if}
				</section>
			{/if}
			{#if same.length > 1}
				<section class="flex min-h-0 flex-col gap-2" aria-label="The same sample at each checkpoint">
					<p class="text-xs text-fg-muted">Same sample, each checkpoint</p>
					<ol class="lt-twins">
						{#each same as twin (twin.round.id)}
							<li>
								<button type="button" class="lt-twin w-full rounded-md border p-1.5 text-left disabled:opacity-50 {twin.current ? 'border-signal bg-signal/10' : 'border-line-strong bg-surface-2 enabled:hover:border-line-hover'}" disabled={!twin.name} aria-pressed={twin.current} data-lt-current={twin.current || undefined} onclick={() => (name = twin.name)}>
									<span class="block h-14 w-14 shrink-0 overflow-hidden rounded bg-surface-3" aria-hidden="true">{#if twin.name}<LoadedImage {images} source={twin.name} alt="" />{/if}</span>
									<span class="flex min-w-0 flex-col">
										<span class="text-sm font-medium">{twin.round.label}</span>
										{#if !twin.name}<span class="text-xs text-fg-muted">Not drawn</span>
										{:else if scored}<span class="font-mono text-xs {twin.round.best ? 'text-success' : 'text-fg-muted'}" title={twin.round.best ? HIGHEST : undefined}>{twin.round.score || NO_SCORE}</span>{/if}
									</span>
								</button>
							</li>
						{/each}
					</ol>
				</section>
			{/if}
			{#if !alone}
				<footer class="mt-auto flex flex-col gap-2">
					{#if onChoose && found.round.choosable}
						<ActionButton variant="primary" wide disabled={found.round.id === picked} onclick={() => onChoose(found.round.id)}>{found.round.id === picked ? 'Chosen for export' : 'Choose this checkpoint'}</ActionButton>
					{/if}
					<p class="lt-viewer-keys flex-wrap gap-x-3 gap-y-1 text-xs text-fg-muted"><span><kbd class={KEY}>←</kbd> <kbd class={KEY}>→</kbd> sample</span><span><kbd class={KEY}>↑</kbd> <kbd class={KEY}>↓</kbd> checkpoint</span><span><kbd class={KEY}>Esc</kbd> close</span></p>
				</footer>
			{/if}
		</aside>
	{/if}
</dialog>
