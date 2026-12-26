import { test } from 'node:test';
import assert from 'node:assert/strict';
import { EXCLUDED, captionChanged, captionOf, captionTypes, idsToSwitch, imageLabel, itemCounts, keepSelected, replaceItem, switchedState, toggleSelected, withAdded, withoutItems } from './items.js';

const item = (id, state = 'active', caption = '') => ({ id, state, caption });

test('the counts split active and excluded items and tell the active ones without a caption', () => {
	const items = [item('1', 'active', 'a pose'), item('2'), item('3', 'excluded'), item('4', 'excluded', ''), item('5', 'excluded')];

	assert.deepEqual(itemCounts(items), { total: 5, active: 2, excluded: 3, uncaptioned: 1 });
	assert.deepEqual(itemCounts([]), { total: 0, active: 0, excluded: 0, uncaptioned: 0 });
});

test('the types other captions were written for are read per style, on active items only', () => {
	const marked = (id, state, captioned_for) => ({ ...item(id, state, 'x'), captioned_for });
	const items = [marked('1', 'active', { prose: 'style' }), marked('2', 'active', { tags: 'object' }), marked('3', 'excluded', { prose: 'style' }), marked('4', 'active', {}), item('5')];

	assert.deepEqual(captionTypes(items), ['style']);
	assert.deepEqual(captionTypes(items, 'tags'), ['object']);
	assert.deepEqual(captionTypes(items, 'json'), []);
});

test('an item switches between active and excluded', () => {
	assert.equal(switchedState(item('1')), 'excluded');
	assert.equal(switchedState(item('1', 'excluded')), 'active');
});

test('a changed item replaces the one with its id and keeps the order', () => {
	const items = [item('1'), item('2'), item('3')];

	assert.deepEqual(replaceItem(items, item('2', 'excluded')), [item('1'), item('2', 'excluded'), item('3')]);
	assert.deepEqual(replaceItem(items, item('9')), items);
});

test('removed items leave the list', () => {
	assert.deepEqual(withoutItems([item('1'), item('2'), item('3')], ['1', '3']), [item('2')]);
});

test('added items join the list in the order of their ids, as the server lists them', () => {
	assert.deepEqual(withAdded([item('01A'), item('01C')], [item('01D'), item('01B')]).map((entry) => entry.id), ['01A', '01B', '01C', '01D']);
});

test('a click selects an item, a second click clears it', () => {
	assert.deepEqual(toggleSelected([], 'a'), ['a']);
	assert.deepEqual(toggleSelected(['a', 'b'], 'a'), ['b']);
});

test('the selection keeps only the items still in the list', () => {
	assert.deepEqual(keepSelected(['a', 'gone', 'c'], [item('a'), item('b'), item('c')]), ['a', 'c']);
});

test('a caption is saved only when its trimmed text differs from the stored one', () => {
	assert.equal(captionChanged(item('1', 'active', 'a pose'), '  a pose \n'), false);
	assert.equal(captionChanged(item('1', 'active', 'a pose'), 'a smile'), true);
	assert.equal(captionChanged(item('1', 'active', 'a pose'), ''), true);
});

test('an image is named by its place in the dataset, counted from 1', () => {
	assert.equal(imageLabel(3), 'Image 3');
	assert.equal(imageLabel(null), 'An image no longer in the dataset');
});

test('a change of state over the selection only touches the selected items in another state', () => {
	const items = [item('1'), item('2', 'excluded'), item('3'), item('4')];

	assert.deepEqual(idsToSwitch(items, ['1', '2', '4'], EXCLUDED), ['1', '4']);
	assert.deepEqual(idsToSwitch(items, ['1', '2', 'gone'], 'active'), ['2']);
	assert.equal(EXCLUDED, 'excluded');
});

test('a caption of another style is read, compared and counted apart from the prose one', () => {
	const tagged = { id: 'a', state: 'active', caption: 'A smile in a park', styled_captions: { tags: 'smile, park' } };
	const plain = { id: 'b', state: 'active', caption: 'A close view' };

	assert.deepEqual([captionOf(tagged), captionOf(tagged, 'tags'), captionOf(plain, 'tags')], ['A smile in a park', 'smile, park', '']);
	assert.equal(captionChanged(tagged, ' smile, park ', 'tags'), false);
	assert.equal(captionChanged(tagged, 'smile', 'tags'), true);
	assert.equal(itemCounts([tagged, plain]).uncaptioned, 0);
	assert.equal(itemCounts([tagged, plain], 'tags').uncaptioned, 1);
});
