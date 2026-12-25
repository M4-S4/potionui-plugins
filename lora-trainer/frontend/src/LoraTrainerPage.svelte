<script>
	import { onDestroy, onMount, untrack } from 'svelte';
	import DatasetMenu from './components/DatasetMenu.svelte';
	import DatasetPage from './components/DatasetPage.svelte';
	import EmptyState from './components/EmptyState.svelte';
	import Frame from './components/Frame.svelte';
	import LoadFailure from './components/LoadFailure.svelte';
	import NewDatasetScreen from './components/NewDatasetScreen.svelte';
	import Notice from './components/Notice.svelte';
	import ResultsScreen from './components/ResultsScreen.svelte';
	import RunScreen from './components/RunScreen.svelte';
	import { createLiveRuns } from './components/liveRuns.svelte.js';
	import { localStore } from './lib/browser.js';
	import { getLibraryItem, getStatus, listDatasets } from './lib/client.js';
	import { createThumbnails } from './lib/media.js';
	import { isAdmin, readStatus, statusNotice } from './lib/status.js';
	import { storedText } from './lib/storage.js';
	import { datasetTabs } from './lib/tabs.js';
	import { DATASETS, NEW_DATASET, RESULT, RUN, datasetView, listView, newDatasetView, resultView, tabOf, viewHash, viewOfHash } from './lib/view.js';

	let { api, user, navigate = undefined, setHeaderHidden = undefined } = $props();

	const LAST = 'dataset';
	const MODELS = '/models';
	const last = storedText('lora-trainer:last-');

	let status = $state.raw(null);
	let statusError = $state('');
	let view = $state.raw(viewOfHash(window.location.hash));
	let datasets = $state.raw([]);
	let loaded = $state(false);
	let loadError = $state('');

	const live = createLiveRuns(untrack(() => api));
	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const message = $derived(statusError ? { tone: 'danger', text: statusError } : status && statusNotice(status));
	const recipes = $derived(status?.recipes ?? []);
	const canTrain = $derived(status?.canTrain === true);
	const byRun = $derived(view.screen === RUN || view.screen === RESULT);
	const datasetId = $derived(view.datasetId ?? live.runs.find(({ id }) => id === view.runId)?.dataset_id ?? null);
	const adding = $derived(view.screen === NEW_DATASET);

	$effect(() => {
		const { pathname, search } = window.location;
		window.history.replaceState(window.history.state, '', `${pathname}${search}${viewHash(view)}`);
	});

	$effect(() => {
		if (datasetId) last.write(localStore(), LAST, datasetId);
	});

	$effect(() => {
		if (view.screen !== DATASETS || !loaded || !status) return;
		const known = last.read(localStore(), LAST);
		const first = datasets.find(({ id }) => id === known) ?? datasets[0];
		if (first) view = datasetView(first.id);
		else if (canTrain) view = newDatasetView();
	});

	onMount(async () => {
		setHeaderHidden?.(true);
		live.poll();
		load();
		const result = await getStatus(api);
		if (result.ok) status = readStatus(result.data);
		else statusError = result.error.message;
	});

	onDestroy(() => {
		setHeaderHidden?.(false);
		live.close();
	});

	async function load() {
		const result = await listDatasets(api);
		if (result.ok) datasets = result.data ?? [];
		loaded = result.ok;
		loadError = result.ok ? '' : result.error.message;
	}

	function show(next) {
		view = next;
		live.poll();
	}

	function changed(next) {
		datasets = datasets.map((dataset) => (dataset.id === next.id ? { ...dataset, ...next } : dataset));
	}

	function created(dataset) {
		show(datasetView(dataset.id));
		load();
	}

	function removed(id) {
		datasets = datasets.filter((dataset) => dataset.id !== id);
		if (id === datasetId) show(listView());
	}
</script>

{#snippet notice()}{#if message}<div class="px-4 pt-3"><Notice tone={message.tone} text={message.text} /></div>{/if}{/snippet}
{#snippet menu(on)}
	<DatasetMenu {api} {recipes} {datasets} runs={live.runs} {thumbnails} currentId={datasetId} {on} {canTrain} onOpen={(id) => show(datasetView(id))} onNew={() => show(newDatasetView())} onChanged={changed} onRemoved={removed} />
{/snippet}
{#snippet crumbs()}{@render menu(true)}{/snippet}

<div class="lt-page flex h-full min-h-0 flex-col bg-canvas text-fg">
	{#if datasetId}
		{#key datasetId}
			<DatasetPage {api} {recipes} admin={isAdmin(user)} {datasetId} {view} tab={tabOf(view)} {live} {menu} {notice} onView={show} onDataset={changed} onOpenModels={() => navigate?.(MODELS)} />
		{/key}
	{:else}
		<Frame tabs={datasetTabs([], [])} tab={byRun ? tabOf(view) : tabOf(datasetView(''))} disabled {live} {notice} {crumbs} onTab={() => {}} onOpenRun={show}>
			{#if adding && recipes.length}
				<NewDatasetScreen {api} {recipes} onCreated={created} onCancel={datasets.length ? () => show(listView()) : undefined} />
			{:else if byRun && live.loaded}
				{#key view.runId}
					{#if view.screen === RUN}
						<RunScreen {api} runId={view.runId} {thumbnails} onChanged={live.poll} onResult={() => show(resultView(view.runId))} onOpenDataset={(id) => show(datasetView(id))} />
					{:else}
						<ResultsScreen {api} datasetId={null} runId={view.runId} runs={[]} onOpen={show} onChanged={live.poll} onOpenDataset={(id) => show(datasetView(id))} />
					{/if}
				{/key}
			{:else}
				<div class="flex-1 p-4">
					{#if loadError || live.error}
						<LoadFailure
							text={loadError || live.error}
							onRetry={() => {
								load();
								live.poll();
							}}
						/>
					{:else if loaded && status && !datasets.length}
						<EmptyState title="No dataset yet" text="You need the right to train to create one. Ask an administrator." />
					{/if}
				</div>
			{/if}
		</Frame>
	{/if}
</div>
