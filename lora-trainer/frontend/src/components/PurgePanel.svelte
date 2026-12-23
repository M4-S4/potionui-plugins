<script>
	import CleanupPanel from './CleanupPanel.svelte';
	import { purgeConfirm, purgeEstimate } from '../lib/cleanup.js';
	import { getPurge, purgeRun } from '../lib/client.js';

	let { api, run, compact = false } = $props();
</script>

<CleanupPanel
	title="Clean up"
	action="Clean up"
	read={() => getPurge(api, run.id)}
	clean={() => purgeRun(api, run.id)}
	describe={purgeEstimate}
	confirmation={(size) => purgeConfirm(run, size)}
	{compact}
/>
