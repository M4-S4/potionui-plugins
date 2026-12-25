<script>
	import { panelId, tabByKey, tabId } from '../lib/tabs.js';

	let { tabs, current, label, disabled = false, onChoose } = $props();

	let list = $state(null);

	function move(event) {
		const next = tabByKey(tabs, current, event.key);
		if (!next || disabled) return;
		event.preventDefault();
		onChoose(next);
		list.querySelector(`#${tabId(next)}`).focus();
	}
</script>

<div bind:this={list} class="lt-dots flex h-14 shrink-0 items-end gap-1 overflow-x-auto border-b border-line px-4 lg:h-[69px]" role="tablist" aria-label={label}>
	{#each tabs as tab (tab.id)}
		<button
			type="button"
			role="tab"
			id={tabId(tab.id)}
			aria-controls={panelId(tab.id)}
			aria-selected={tab.id === current}
			tabindex={tab.id === current ? 0 : -1}
			disabled={disabled && tab.id !== current}
			class="flex h-10 items-center gap-2 whitespace-nowrap rounded-t-md border-b-2 px-4 text-sm font-semibold disabled:cursor-not-allowed disabled:opacity-50 {tab.id === current ? 'border-fg bg-surface-2 text-fg' : 'border-transparent text-fg-muted hover:text-fg'}"
			onclick={() => onChoose(tab.id)}
			onkeydown={move}
		>
			{tab.label}{#if tab.amount}<span class="font-mono text-xs font-normal text-fg-subtle">{tab.amount}</span>{/if}
		</button>
	{/each}
</div>
