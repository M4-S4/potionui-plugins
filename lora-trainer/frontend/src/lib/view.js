export const DATASETS = 'datasets';
export const DATASET = 'dataset';

export function listView() {
	return { screen: DATASETS, datasetId: null };
}

export function datasetView(datasetId) {
	return { screen: DATASET, datasetId };
}
