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

<div bind:this={list} class="flex shrink-0 divide-x divide-line-strong border-t border-line bg-surface-1 lg:ml-1 lg:rounded-md lg:border lg:border-line-strong" role="tablist" aria-label={label}>
	{#each tabs as tab (tab.id)}
		<button
			type="button"
			role="tab"
			id={tabId(tab.id)}
			aria-controls={panelId(tab.id)}
			aria-selected={tab.id === current}
			tabindex={tab.id === current ? 0 : -1}
			disabled={disabled && tab.id !== current}
			class="flex h-10 flex-1 items-center justify-center gap-2 whitespace-nowrap px-3 text-sm focus-visible:z-10 disabled:cursor-not-allowed disabled:opacity-50 lg:h-8 lg:first:rounded-l-md lg:last:rounded-r-md {tab.id === current ? 'bg-signal/10 font-semibold text-signal' : 'text-fg-muted hover:text-fg'}"
			onclick={() => onChoose(tab.id)}
			onkeydown={move}
		>
			{tab.label}{#if tab.amount}<span class="font-mono text-xs font-normal text-fg-subtle">{tab.amount}</span>{/if}
		</button>
	{/each}
</div>
