<script>
	import { onMount } from 'svelte';
	import DatasetScreen from './components/DatasetScreen.svelte';
	import DatasetsScreen from './components/DatasetsScreen.svelte';
	import Notice from './components/Notice.svelte';
	import { getStatus } from './lib/client.js';
	import { readStatus, statusNotice } from './lib/status.js';
	import { DATASET, datasetView, listView } from './lib/view.js';

	let { api } = $props();

	let status = $state.raw(null);
	let statusError = $state('');
	let view = $state.raw(listView());

	const notice = $derived(status ? statusNotice(status) : null);

	onMount(async () => {
		const result = await getStatus(api);
		if (result.ok) status = readStatus(result.data);
		else statusError = result.error.message;
	});
</script>

<div class="mx-auto flex w-full max-w-6xl flex-col gap-4 p-4 text-fg">
	{#if statusError}
		<Notice tone="danger" text={statusError} />
	{:else if notice}
		<Notice tone={notice.tone} text={notice.text} />
	{/if}
	{#if view.screen === DATASET}
		<DatasetScreen {api} datasetId={view.datasetId} onBack={() => (view = listView())} />
	{:else}
		<DatasetsScreen {api} canTrain={status?.canTrain === true} onOpen={(id) => (view = datasetView(id))} />
	{/if}
</div>
