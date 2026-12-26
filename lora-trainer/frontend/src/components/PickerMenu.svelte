<script>
	import Icon from './Icon.svelte';
	import Popover from './Popover.svelte';
	import { nextRow, rowsOf } from '../lib/menus.js';

	let { label, placeholder, empty, anchor, groupsFor, current, onChoose, onClose, thumb = undefined, extra = undefined, footer = undefined } = $props();

	const uid = $props.id();
	let query = $state('');
	let active = $state(null);
	const groups = $derived(groupsFor(query));
	const rows = $derived(rowsOf(groups));

	function choose(row) {
		if (row.disabled) return;
		onClose();
		if (row.id !== current) onChoose(row.id);
	}

	function move(event) {
		if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
			event.preventDefault();
			active = nextRow(rows, active, event.key);
			document.getElementById(`${uid}-${active}`)?.scrollIntoView({ block: 'nearest' });
		} else if (event.key === 'Enter') {
			const row = rows.find(({ id }) => id === active) ?? (query ? rows.find(({ disabled }) => !disabled) : null);
			if (row) choose(row);
		}
	}
</script>

<Popover {label} {anchor} {onClose}>
	<div class="flex h-11 shrink-0 items-center gap-2.5 border-b border-line px-3.5 text-fg-subtle">
		<Icon name="search" />
		<input
			class="min-w-0 flex-1 border-0 bg-transparent p-0 text-base text-fg outline-none placeholder:text-fg-subtle focus:ring-0"
			type="text"
			role="combobox"
			aria-expanded="true"
			aria-controls="{uid}-list"
			aria-activedescendant={active ? `${uid}-${active}` : undefined}
			aria-label={placeholder}
			{placeholder}
			autocomplete="off"
			bind:value={query}
			oninput={() => (active = null)}
			onkeydown={move}
		/>
		<button type="button" class="p-1 hover:text-fg" aria-label="Close" onclick={onClose}><Icon name="close" size="h-3.5 w-3.5" /></button>
	</div>
	<div class="min-h-0 flex-1 overflow-y-auto pb-2" id="{uid}-list" role="listbox" aria-label={label}>
		{#each groups as group (group.label)}
			<div class="flex justify-between px-3.5 pb-1 pt-2.5 text-sm text-fg-subtle" role="presentation">
				<span>{group.label}</span><span class="font-mono tabular-nums">{group.rows.length}</span>
			</div>
			{#each group.rows as row (row.id)}
				<div class="mx-1.5 rounded {row.id === current ? 'lt-current bg-signal/10' : row.id === active ? 'bg-surface-3' : 'hover:bg-surface-2'}">
					<div class="flex items-center">
						<button
							type="button"
							tabindex="-1"
							id="{uid}-{row.id}"
							role="option"
							aria-selected={row.id === current}
							aria-disabled={row.disabled ? 'true' : undefined}
							class="flex min-h-[52px] min-w-0 flex-1 items-center gap-3 px-2 py-1.5 text-left {row.disabled ? 'cursor-not-allowed' : ''}"
							onclick={() => choose(row)}
						>
							{#if thumb}{@render thumb(row)}{:else}{@render file(row)}{/if}
							<span class="flex min-w-0 flex-1 flex-col gap-0.5">
								<span class="truncate text-base font-medium {row.disabled ? 'text-fg-muted' : 'text-fg'}" title={row.title}>{row.title}</span>
								<span class="text-sm text-fg-subtle">{row.text}{#if row.note}{row.text ? ' · ' : ''}<span class="text-warning">{row.note}</span>{/if}</span>
							</span>
							{#if row.aside}<span class="shrink-0 text-sm font-semibold tabular-nums text-fg">{row.aside}</span>{/if}
							{#if row.id === current}<span class="text-signal"><Icon name="check" size="h-3.5 w-3.5" /></span>{/if}
						</button>
						{@render extra?.(row)}
					</div>
				</div>
			{/each}
		{:else}
			<p class="px-4 py-5 text-sm text-fg-muted">{query ? `Nothing matches "${query.trim()}".` : empty}</p>
		{/each}
	</div>
	{#if footer}<div class="flex shrink-0 items-center gap-2 border-t border-line px-2.5 py-2 text-sm text-fg-subtle">{@render footer()}</div>{/if}
</Popover>

{#snippet file(row)}
	<span class="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-surface-3 text-fg-muted {row.disabled ? 'opacity-50' : ''}"><Icon name="cube" /></span>
{/snippet}
