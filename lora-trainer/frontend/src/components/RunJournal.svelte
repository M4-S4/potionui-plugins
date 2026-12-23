<script>
	import Panel from './Panel.svelte';
	import { eventTime } from '../lib/format.js';

	let { journal } = $props();

	const TONES = { warning: 'text-warning', danger: 'text-danger' };
</script>

<Panel title="Journal" gap="gap-2">
	{#if journal.length}
		<ol class="flex flex-col gap-1 text-sm">
			{#each journal as entry, index (index)}
				<li class="flex gap-3">
					<span class="shrink-0 font-mono text-xs text-fg-subtle">{eventTime(entry.ts)?.toLocaleTimeString() ?? ''}</span>
					<span class={TONES[entry.tone] ?? 'text-fg'}>{entry.text}</span>
				</li>
			{/each}
		</ol>
	{:else}
		<p class="text-sm text-fg-muted">Nothing in the journal yet.</p>
	{/if}
</Panel>
