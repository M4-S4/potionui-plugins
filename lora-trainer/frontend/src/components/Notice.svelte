<script>
	let { tone, text } = $props();

	const TONES = {
		success: 'border-success/40 bg-success/10 text-success',
		warning: 'border-warning/40 bg-warning/10 text-warning',
		danger: 'border-danger/40 bg-danger/10 text-danger'
	};
</script>

<p role={tone === 'danger' ? 'alert' : 'status'} class="rounded-md border px-3 py-2 text-sm {TONES[tone]}">{text}</p>
