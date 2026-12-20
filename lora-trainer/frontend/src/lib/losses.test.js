import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MIN_SAMPLES, SLOW_RATIO, hardestBand, ratioLabel, readLosses, slowImages } from './losses.js';

const image = (file, relative, samples = 5, bands = [null, null, null, null]) => ({ file, item_id: `item-${file}`, media_ref: { kind: 'library', item_id: file }, samples, relative, bands });

test('the losses read keep the dataset, the sample count and well formed images only', () => {
	const read = readLosses({ dataset_id: 'd1', samples: 12, images: [image('a.png', 1.5), { file: 3 }, null, image('b.png', null)] });

	assert.equal(read.datasetId, 'd1');
	assert.equal(read.samples, 12);
	assert.deepEqual(read.images.map((entry) => entry.file), ['a.png', 'b.png']);
	assert.deepEqual(readLosses(undefined), { datasetId: null, samples: 0, images: [] });
});

test('slow images are those at 1.2 times the average or more, seen on three samples or more, hardest first', () => {
	assert.equal(SLOW_RATIO, 1.2);
	assert.equal(MIN_SAMPLES, 3);
	const read = readLosses({ samples: 30, images: [image('a.png', 1.19), image('b.png', 1.2), image('c.png', 2.4), image('d.png', 3, 2), image('e.png', null)] });

	assert.deepEqual(slowImages(read).map((entry) => entry.file), ['c.png', 'b.png']);
});

test('the ratio reads as times the average loss with one decimal', () => {
	assert.equal(ratioLabel(1.234), '1.2× the average loss');
	assert.equal(ratioLabel(2), '2.0× the average loss');
});

test('the hardest noise band is named with its ratio and absent when no band has one', () => {
	assert.equal(hardestBand([1.1, null, 2.04, 1.5]), 'hardest at medium-high noise (2.0×)');
	assert.equal(hardestBand([3, 1, 1, 1]), 'hardest at low noise (3.0×)');
	assert.equal(hardestBand([1, 1, 1, 1.4]), 'hardest at high noise (1.4×)');
	assert.equal(hardestBand([null, null, null, null]), '');
	assert.equal(hardestBand(undefined), '');
});
