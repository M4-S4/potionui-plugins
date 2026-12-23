<script>
	import { onMount } from 'svelte';
	import DatasetPage from './components/DatasetPage.svelte';
	import CachePanel from './components/CachePanel.svelte';
	import DatasetsScreen from './components/DatasetsScreen.svelte';
	import Notice from './components/Notice.svelte';
	import ResultScreen from './components/ResultScreen.svelte';
	import RunScreen from './components/RunScreen.svelte';
	import { getStatus } from './lib/client.js';
	import { isAdmin, readStatus, statusNotice } from './lib/status.js';
	import { DATASET_TABS, RESULT, RUN, datasetView, listView, resultView, resultsView, runView, viewHash, viewOfHash } from './lib/view.js';

	let { api, user } = $props();

	let status = $state.raw(null);
	let statusError = $state('');
	let view = $state.raw(viewOfHash(window.location.hash));

	const notice = $derived(status ? statusNotice(status) : null);

	$effect(() => {
		const { pathname, search } = window.location;
		window.history.replaceState(window.history.state, '', `${pathname}${search}${viewHash(view)}`);
	});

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
	{#if DATASET_TABS.includes(view.screen)}
		<DatasetPage
			{api}
			admin={isAdmin(user)}
			datasetId={view.datasetId}
			tab={view.screen}
			onTab={(screen) => (view = { ...view, screen })}
			onBack={() => (view = listView())}
			onLaunched={(id) => (view = runView(id))}
			onOpenRun={(opened) => (view = opened)}
		/>
	{:else if view.screen === RUN}
		<RunScreen {api} runId={view.runId} onBack={() => (view = listView())} onResult={() => (view = resultView(view.runId))} onOpenDataset={(id) => (view = datasetView(id))} onResults={(id) => (view = resultsView(id))} />
	{:else if view.screen === RESULT}
		<ResultScreen {api} runId={view.runId} onBack={() => (view = listView())} onRun={() => (view = runView(view.runId))} onOpenDataset={(id) => (view = datasetView(id))} onResults={(id) => (view = resultsView(id))} />
	{:else}
		<DatasetsScreen
			{api}
			canTrain={status?.canTrain === true}
			onOpen={(id) => (view = datasetView(id))}
			onOpenRun={(opened) => (view = opened)}
		/>
		{#if isAdmin(user)}
			<CachePanel {api} />
		{/if}
	{/if}
</div>
