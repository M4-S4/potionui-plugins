<script>
	import CleanupPanel from './CleanupPanel.svelte';
	import { cacheConfirm, cacheEstimate } from '../lib/cleanup.js';
	import { clearCache, getCache } from '../lib/client.js';

	let { api } = $props();
</script>

<CleanupPanel title="Training cache" compact action="Clear cache" read={() => getCache(api)} clean={() => clearCache(api)} describe={cacheEstimate} confirmation={cacheConfirm} />
