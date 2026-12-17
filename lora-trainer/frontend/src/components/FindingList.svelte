<script>
	import { imageLabel } from '../lib/items.js';

	let { title, tone, group } = $props();

	const TONES = { danger: 'text-danger', warning: 'text-warning' };
</script>

{#if group.global.length || group.images.length}
	<div class="flex flex-col gap-1.5">
		<h3 class="text-sm font-semibold {TONES[tone]}">{title}</h3>
		<ul class="flex flex-col gap-1 text-sm text-fg">
			{#each group.global as message, index (index)}
				<li>{message}</li>
			{/each}
			{#each group.images as image (image.itemId)}
				<li>
					<span class="font-medium">{imageLabel(image.position)}</span>
					<ul class="ml-4 list-disc text-fg-muted">
						{#each image.messages as message, index (index)}
							<li>{message}</li>
						{/each}
					</ul>
				</li>
			{/each}
		</ul>
	</div>
{/if}
