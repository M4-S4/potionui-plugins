import { test } from 'node:test';
import assert from 'node:assert/strict';
import { MAX_VARIANTS, canAddVariant, cleanVariants, itemVariants, variantsChanged } from './variants.js';

test('an item lists its variants and an item from before variants has none', () => {
	assert.deepEqual(itemVariants({ variants: ['sitting'] }), ['sitting']);
	assert.deepEqual(itemVariants({}), []);
	assert.deepEqual(itemVariants({ variants: null }), []);
});

test('drafts are cleaned to trimmed texts without blanks or repeats, in their order', () => {
	assert.deepEqual(cleanVariants([' sitting ', '', 'walking', 'sitting', '  ']), ['sitting', 'walking']);
	assert.deepEqual(cleanVariants([]), []);
});

test('variants changed only when the cleaned drafts differ from the stored ones', () => {
	const item = { variants: ['sitting', 'walking'] };
	assert.equal(variantsChanged(item, [' sitting', 'walking ', '']), false);
	assert.equal(variantsChanged(item, ['walking', 'sitting']), true);
	assert.equal(variantsChanged(item, ['sitting']), true);
	assert.equal(variantsChanged({}, ['']), false);
	assert.equal(variantsChanged({}, ['new']), true);
});

test('a variant can be added up to three per image', () => {
	assert.equal(MAX_VARIANTS, 3);
	assert.equal(canAddVariant(['a', 'b']), true);
	assert.equal(canAddVariant(['a', 'b', 'c']), false);
});
