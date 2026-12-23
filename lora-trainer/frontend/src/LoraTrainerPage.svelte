<script>
	import { onMount } from 'svelte';
	import CachePanel from './components/CachePanel.svelte';
	import DatasetPage from './components/DatasetPage.svelte';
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

	const notice = $derived(status && statusNotice(status));
	const show = (next) => (view = next);
	const moves = {
		onBack: () => show(listView()),
		onOpenDataset: (id) => show(datasetView(id)),
		onResults: (id) => show(resultsView(id))
	};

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
			onTab={(screen) => show({ ...view, screen })}
			onBack={moves.onBack}
			onLaunched={(id) => show(runView(id))}
			onOpenRun={show}
		/>
	{:else if view.screen === RUN}
		<RunScreen {api} runId={view.runId} onResult={() => show(resultView(view.runId))} {...moves} />
	{:else if view.screen === RESULT}
		<ResultScreen {api} runId={view.runId} onRun={() => show(runView(view.runId))} {...moves} />
	{:else}
		<DatasetsScreen
			{api}
			canTrain={status?.canTrain === true}
			onOpen={moves.onOpenDataset}
			onOpenRun={show}
		/>
		{#if isAdmin(user)}
			<CachePanel {api} />
		{/if}
	{/if}
</div>
