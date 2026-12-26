<script>
	import { onMount } from 'svelte';

	let { label, anchor, width = 480, above = false, onClose, children } = $props();

	const EDGE = 8;
	const GAP = 6;
	const PHONE = 640;

	let panel = $state(null);
	let place = $state('');

	function settle() {
		if (window.innerWidth < PHONE) {
			const under = window.innerHeight - anchor.closest('.lt-page').getBoundingClientRect().bottom;
			place = `inset: ${EDGE}px ${EDGE}px ${under + EDGE}px;`;
			return;
		}
		const box = anchor.getBoundingClientRect();
		const wide = Math.min(width, window.innerWidth - 2 * EDGE);
		const left = Math.max(EDGE, Math.min(box.left, window.innerWidth - wide - EDGE));
		const under = window.innerHeight - box.bottom - GAP - EDGE;
		const over = box.top - GAP - EDGE;
		const up = above || (under < 280 && over > under);
		const vertical = up ? `bottom: ${window.innerHeight - box.top + GAP}px; max-height: ${over}px;` : `top: ${box.bottom + GAP}px; max-height: ${under}px;`;
		place = `left: ${left}px; width: ${wide}px; ${vertical}`;
	}

	function leave(event) {
		if (!panel?.contains(event.target) && !anchor.contains(event.target)) onClose();
	}

	function escape(event) {
		if (event.key !== 'Escape' || event.defaultPrevented) return;
		event.preventDefault();
		onClose();
		anchor.querySelector('button')?.focus();
	}

	onMount(() => {
		settle();
		panel.querySelector('input, button')?.focus();
	});
</script>

<svelte:window onresize={settle} onscrollcapture={(event) => !panel?.contains(event.target) && settle()} onpointerdowncapture={leave} onkeydown={escape} />

<div bind:this={panel} class="lt-popover fixed z-50 flex flex-col overflow-hidden rounded-xl border border-line-strong bg-surface-1 shadow-overlay" style={place} role="dialog" aria-label={label}>
	{@render children()}
</div>
