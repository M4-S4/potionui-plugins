import { test } from 'node:test';
import assert from 'node:assert/strict';
import { FITTED, fitScale, panned, pointerZoom, settled, toggled, zoomTo } from './zoom.js';

const BOX = { width: 800, height: 600 };
const IMAGE = { width: 1200, height: 1200 };

test('an image fills the stage without being cut, whether it is larger or smaller', () => {
	assert.equal(fitScale(BOX, IMAGE), 0.5);
	assert.equal(fitScale(BOX, { width: 400, height: 200 }), 2);
	assert.equal(fitScale(BOX, { width: 0, height: 0 }), 1);
	assert.equal(fitScale({ width: 0, height: 0 }, IMAGE), 1);
});

test('the view follows the stage until it is zoomed', () => {
	assert.deepEqual(settled(FITTED, BOX, IMAGE), { scale: 0.5, x: 0, y: 0, zoomed: false });
	assert.deepEqual(settled(FITTED, { width: 1200, height: 1200 }, IMAGE), { scale: 1, x: 0, y: 0, zoomed: false });
	assert.deepEqual(settled({ scale: 1, x: 10, y: 0 }, BOX, IMAGE), { scale: 1, x: 10, y: 0, zoomed: true });
});

test('a zoom keeps the point under the pointer in place', () => {
	const point = { x: 100, y: -50 };
	const view = zoomTo(FITTED, 1, BOX, IMAGE, point);

	assert.deepEqual(view, { scale: 1, x: -100, y: 50 });
	const before = (point.x - 0) / 0.5;
	assert.equal((point.x - view.x) / view.scale, before);
});

test('the image cannot be dragged past its edges, and stays centred on a side that fits', () => {
	const view = zoomTo(FITTED, 1, BOX, IMAGE);

	assert.deepEqual(panned(view, 1000, -1000, BOX, IMAGE), { scale: 1, x: 200, y: -300 });
	assert.deepEqual(panned({ scale: 0.6, x: 0, y: 0 }, 50, 30, BOX, IMAGE), { scale: 0.6, x: 0, y: 30 });
	assert.equal(panned(FITTED, 50, 50, BOX, IMAGE), FITTED);
});

test('a zoomed image is brought back inside when the stage grows', () => {
	assert.deepEqual(settled({ scale: 1, x: 200, y: 300 }, { width: 1000, height: 1000 }, IMAGE), { scale: 1, x: 100, y: 100, zoomed: true });
});

test('the zoom stops at the whole image and at four times its pixels', () => {
	assert.equal(zoomTo({ scale: 1, x: 0, y: 0 }, 0.3, BOX, IMAGE), FITTED);
	assert.equal(zoomTo({ scale: 1, x: 0, y: 0 }, 0.5, BOX, IMAGE), FITTED);
	assert.equal(zoomTo(FITTED, 50, BOX, IMAGE).scale, 4);
});

test('a small image shown larger than its pixels can still be seen at 100%', () => {
	const small = { width: 300, height: 300 };

	assert.deepEqual(zoomTo(FITTED, 1, BOX, small), { scale: 1, x: 0, y: 0 });
	assert.equal(settled({ scale: 1, x: 0, y: 0 }, BOX, small).zoomed, false);
	assert.equal(zoomTo(FITTED, 0.2, BOX, small).scale, 1);
});

test('a click goes to 100%, to twice the size when that changes little, and back to the whole image', () => {
	assert.equal(toggled(FITTED, BOX, IMAGE).scale, 1);
	assert.equal(toggled(FITTED, { width: 1100, height: 1100 }, IMAGE).scale, 1100 / 600);
	assert.equal(toggled({ scale: 1, x: 0, y: 0 }, BOX, IMAGE), FITTED);
});

test('two fingers zoom by how far they moved apart', () => {
	assert.equal(pointerZoom([{ x: 0, y: 0 }, { x: 30, y: 40 }], [{ x: 0, y: 0 }, { x: 60, y: 80 }]), 2);
	assert.equal(pointerZoom([{ x: 5, y: 5 }, { x: 5, y: 5 }], [{ x: 0, y: 0 }, { x: 60, y: 80 }]), 1);
});
