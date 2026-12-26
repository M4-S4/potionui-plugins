<script>
	import { panelId, tabId } from '../lib/tabs.js';

	let { id, hidden = false, children } = $props();
</script>

<div class="lt-screen" role="tabpanel" id={hidden ? undefined : panelId(id)} aria-labelledby={tabId(id)} {hidden}>
	{@render children()}
</div>
