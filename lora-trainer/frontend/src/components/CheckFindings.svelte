<script>
	import FindingImage from './FindingImage.svelte';
	import FindingList from './FindingList.svelte';
	import Panel from './Panel.svelte';

	let { report, items, thumbnails, editor, element = $bindable(null) } = $props();

	const REMOVE = 'Remove this image from the dataset? The image stays where it came from.';
</script>

<Panel title="What the check found" extra="scroll-mt-4" bind:element>
	<FindingList title="To fix before the run can start" tone="danger" messages={report.blocking} />
	<FindingList title="Good to know" tone="warning" messages={report.warnings} />
	{#if report.images.length}
		<div class="flex flex-col gap-2">
			<h3 class="text-sm font-semibold text-fg">Images to look at ({report.images.length})</h3>
			<ul class="flex flex-col gap-2">
				{#each report.images as entry (entry.itemId)}
					<FindingImage
						{entry}
						{items}
						{thumbnails}
						style={report.captionStyle}
						onCaption={editor.caption}
						onVariants={editor.vary}
						onSwitch={editor.switchState}
						onRemove={(item) => editor.remove([item.id], REMOVE)}
					/>
				{/each}
			</ul>
		</div>
	{/if}
</Panel>
