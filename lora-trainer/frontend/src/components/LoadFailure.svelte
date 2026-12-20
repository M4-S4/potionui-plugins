<script>
	import ActionButton from './ActionButton.svelte';
	import Notice from './Notice.svelte';

	let { text, onRetry } = $props();
</script>

<div class="flex flex-col items-start gap-2">
	<Notice tone="danger" {text} />
	<ActionButton onclick={onRetry}>Try again</ActionButton>
</div>
