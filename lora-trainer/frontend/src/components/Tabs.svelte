<script>
	import { tabByKey } from '../lib/tabs.js';

	let { tabs, current, label, onChoose } = $props();

	let list = $state(null);

	function move(event) {
		const next = tabByKey(tabs, current, event.key);
		if (!next) return;
		event.preventDefault();
		onChoose(next);
		list.querySelector(`#tab-${next}`).focus();
	}
</script>

<div bind:this={list} class="flex gap-1 overflow-x-auto border-b border-line" role="tablist" aria-label={label}>
	{#each tabs as tab (tab.id)}
		<button
			type="button"
			role="tab"
			id="tab-{tab.id}"
			aria-controls="panel-{tab.id}"
			aria-selected={tab.id === current}
			tabindex={tab.id === current ? 0 : -1}
			class="whitespace-nowrap border-b-2 px-4 py-2 text-sm font-medium {tab.id === current ? 'border-signal text-fg' : 'border-transparent text-fg-muted hover:text-fg'}"
			onclick={() => onChoose(tab.id)}
			onkeydown={move}
		>
			{tab.label}{#if tab.amount}<span class="ml-1.5 text-fg-muted">{tab.amount}</span>{/if}
		</button>
	{/each}
</div>
