<script>
	import { FIELD } from './field.js';
	import { canAddVariant, cleanVariants, itemVariants, variantsChanged } from '../lib/variants.js';

	let { item, label, onVariants } = $props();

	let drafts = $state([]);

	$effect(() => {
		drafts = [...itemVariants(item)];
	});

	function save() {
		if (variantsChanged(item, drafts)) onVariants(item, cleanVariants(drafts));
	}

	function drop(place) {
		drafts = drafts.filter((_, index) => index !== place);
		save();
	}
</script>

{#each drafts as _, index (index)}
	<div class="flex items-start gap-1">
		<textarea class="{FIELD} min-h-12 flex-1 resize-y" aria-label="Variant {index + 1} of the caption of {label}" placeholder="The same image told in other words" bind:value={drafts[index]} onblur={save}></textarea>
		<button type="button" class="text-xs text-fg-muted hover:text-danger" aria-label="Remove variant {index + 1} of the caption of {label}" onclick={() => drop(index)}>Remove</button>
	</div>
{/each}
{#if canAddVariant(drafts)}
	<button type="button" class="self-start text-xs text-fg-muted hover:text-fg" onclick={() => (drafts = [...drafts, ''])}>Add a caption variant</button>
{/if}
