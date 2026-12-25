<script>
	import { onMount, untrack } from 'svelte';
	import Frame from './Frame.svelte';
	import ImagesScreen from './ImagesScreen.svelte';
	import LaunchBar from './LaunchBar.svelte';
	import ModelMenu from './ModelMenu.svelte';
	import ResultsScreen from './ResultsScreen.svelte';
	import RunScreen from './RunScreen.svelte';
	import TrainingScreen from './TrainingScreen.svelte';
	import { createTraining } from './training.svelte.js';
	import { getLibraryItem } from '../lib/client.js';
	import { recipeOf } from '../lib/datasetForm.js';
	import { ACTIVE } from '../lib/items.js';
	import { createThumbnails } from '../lib/media.js';
	import { isLive } from '../lib/runs.js';
	import { datasetTabs, runsOf } from '../lib/tabs.js';
	import { DATASET, NEW_RUN, RESULTS, RUN, datasetView, newRunView, resultView, resultsView, runView } from '../lib/view.js';

	let { api, admin, recipes, dataset = $bindable(), items = $bindable(), view, tab, live, menu, notice, onView, onDataset, onOpenModels } = $props();

	const VIEWS = { [DATASET]: datasetView, [NEW_RUN]: newRunView, [RESULTS]: resultsView };

	let opened = $state(null);
	const thumbnails = createThumbnails((id) => getLibraryItem(api, id));
	const own = $derived(runsOf(live.runs, dataset.id));
	const cover = $derived(items.find(({ state }) => state === ACTIVE)?.media_ref ?? null);
	const running = $derived(own.find(isLive));
	const viewed = $derived(own.find(({ id }) => id === view.runId));
	const settings = $derived(view.screen === NEW_RUN);
	const training = createTraining({
		api: untrack(() => api),
		isAdmin: () => admin,
		getDataset: () => dataset,
		getItems: () => items,
		isActive: () => settings,
		onFindings: () => onView(newRunView(dataset.id)),
		onLaunched: (id) => {
			live.poll();
			onView(runView(id, dataset.id));
		}
	});

	onMount(training.load);

	function showTab(id) {
		if (id === tab) return;
		onView(id === NEW_RUN && running ? runView(running.id, dataset.id) : VIEWS[id](dataset.id));
	}

	function changed(next) {
		dataset = { ...dataset, ...next };
		onDataset(dataset);
	}

	function openItem(id) {
		opened = id;
		onView(datasetView(dataset.id));
	}
</script>

{#snippet bar()}<LaunchBar {training} {dataset} {cover} {thumbnails} />{/snippet}
{#snippet crumbs()}
	{@render menu(tab === DATASET)}
	<span class="text-lg text-fg-subtle" aria-hidden="true">›</span>
	<ModelMenu {training} {viewed} runs={live.runs} on={tab === NEW_RUN} onChosen={() => onView(newRunView(dataset.id))} {onOpenModels} />
{/snippet}

<Frame tabs={datasetTabs(items, own)} {tab} {live} viewedId={view.runId} {notice} {crumbs} onTab={showTab} onOpenRun={onView}>
	<ImagesScreen {api} {recipes} {dataset} bind:items bind:opened hidden={tab !== DATASET} {thumbnails} modelStyle={training.captionStyle} family={training.family} onDataset={changed} {bar} />
	<TrainingScreen {api} {admin} byFace={recipeOf(recipes, dataset.recipe)?.likeness === 'face'} {training} bind:items hidden={!settings} {thumbnails} liveRuns={live.shown} onOpenRun={onView} onOpenItem={openItem} {bar} />
	{#if view.screen === RUN}
		{#key view.runId}
			<RunScreen
				{api}
				runId={view.runId}
				name={dataset.name}
				{thumbnails}
				onChanged={live.poll}
				onResult={() => onView(resultView(view.runId, dataset.id))}
				onOpenDataset={() => onView(datasetView(dataset.id))}
				onAnother={() => onView(newRunView(dataset.id))}
			/>
		{/key}
	{:else if tab === RESULTS}
		<ResultsScreen {api} datasetId={dataset.id} runId={view.runId} runs={own} onOpen={onView} onChanged={live.poll} onOpenDataset={() => onView(datasetView(dataset.id))} />
	{/if}
</Frame>
