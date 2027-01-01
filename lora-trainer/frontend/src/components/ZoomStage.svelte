<script>
	import Icon from './Icon.svelte';
	import { FITTED, panned, pointerZoom, settled, toggled, zoomTo } from '../lib/zoom.js';

	let { src, alt, missing = false, view = $bindable(FITTED), onOutside, onSwipe, children } = $props();

	const STEP = 1.4;
	const WHEEL = 0.0015;
	const LINE = 16;
	const STILL = 6;
	const SWIPE = 50;
	const MOUSE = 'mouse';
	const CONTROLS = 'button, [data-lt-controls]';
	const TOOL = 'flex h-9 min-w-9 items-center justify-center rounded px-2 text-sm text-fg hover:bg-surface-3';

	let width = $state(0);
	let height = $state(0);
	let image = $state.raw({ width: 0, height: 0 });
	let dragging = $state(false);

	const box = $derived({ width, height });
	const shown = $derived(settled(view, box, image));

	export function zoomBy(factor, point) {
		view = zoomTo(view, shown.scale * factor, box, image, point);
	}

	function measure({ currentTarget }) {
		image = { width: currentTarget.naturalWidth, height: currentTarget.naturalHeight };
	}

	function gestures(node) {
		const held = new Map();
		let travelled = 0;
		let several = false;
		let start = null;

		const pointOf = (event) => {
			const edge = node.getBoundingClientRect();
			return { x: event.clientX - edge.left - edge.width / 2, y: event.clientY - edge.top - edge.height / 2 };
		};
		const between = ([first, second]) => ({ x: (first.x + second.x) / 2, y: (first.y + second.y) / 2 });

		function wheel(event) {
			event.preventDefault();
			zoomBy(Math.exp(-event.deltaY * (event.deltaMode ? LINE : 1) * WHEEL), pointOf(event));
		}

		function down(event) {
			if (event.button || event.target.closest(CONTROLS)) return;
			const point = pointOf(event);
			if (!held.size) {
				travelled = 0;
				several = false;
				start = point;
			}
			held.set(event.pointerId, point);
			several ||= held.size > 1;
			node.setPointerCapture(event.pointerId);
		}

		function move(event) {
			const last = held.get(event.pointerId);
			if (!last) return;
			const before = [...held.values()];
			const point = pointOf(event);
			held.set(event.pointerId, point);
			const [dx, dy] = [point.x - last.x, point.y - last.y];
			travelled += Math.abs(dx) + Math.abs(dy);
			if (held.size === 2) return zoomBy(pointerZoom(before, [...held.values()]), between([...held.values()]));
			dragging = view !== FITTED;
			view = panned(view, dx, dy, box, image);
		}

		function release(event) {
			if (!held.delete(event.pointerId) || held.size) return;
			dragging = false;
			if (event.type === 'pointercancel' || several) return;
			const point = pointOf(event);
			if (travelled < STILL) return press(point);
			const sideways = point.x - start.x;
			if (view === FITTED && event.pointerType !== MOUSE && Math.abs(sideways) > SWIPE) onSwipe(sideways < 0 ? 1 : -1);
		}

		function press(point) {
			const outside = Math.abs(point.x - shown.x) > (image.width * shown.scale) / 2 || Math.abs(point.y - shown.y) > (image.height * shown.scale) / 2;
			if (outside) onOutside();
			else view = toggled(view, box, image, point);
		}

		const heard = { wheel, pointerdown: down, pointermove: move, pointerup: release, pointercancel: release };
		for (const [name, listener] of Object.entries(heard)) node.addEventListener(name, listener, { passive: false });
		return () => {
			for (const [name, listener] of Object.entries(heard)) node.removeEventListener(name, listener);
		};
	}
</script>

<div
	{@attach gestures}
	bind:clientWidth={width}
	bind:clientHeight={height}
	class="lt-zoom relative min-h-0 min-w-0 overflow-hidden {dragging ? 'cursor-grabbing' : view === FITTED ? 'cursor-zoom-in' : 'cursor-grab'}"
>
	{#if missing}
		<p class="flex h-full items-center justify-center p-8 text-center text-sm text-fg-muted">This image could not be read.</p>
	{:else if src}
		<img {src} {alt} onload={measure} draggable="false" class="lt-zoomed absolute left-1/2 top-1/2 select-none" style="transform: translate(-50%, -50%) translate({shown.x}px, {shown.y}px) scale({shown.scale})" />
	{/if}
	{@render children?.()}
	<div class="absolute bottom-3 left-3 flex cursor-default items-center gap-1 rounded-lg border border-line-strong bg-surface-1 p-1" data-lt-controls>
		<button type="button" class={TOOL} aria-label="Zoom out" onclick={() => zoomBy(1 / STEP)}><Icon name="minus" /></button>
		<output class="w-12 text-center font-mono text-xs text-fg" aria-label="Zoom">{Math.round(shown.scale * 100)}%</output>
		<button type="button" class={TOOL} aria-label="Zoom in" onclick={() => zoomBy(STEP)}><Icon name="plus" /></button>
		<button type="button" class={TOOL} onclick={() => (view = FITTED)}>Fit</button>
		<button type="button" class={TOOL} onclick={() => (view = zoomTo(view, 1, box, image))}>100%</button>
	</div>
</div>
