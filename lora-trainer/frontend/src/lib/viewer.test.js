import { test } from 'node:test';
import assert from 'node:assert/strict';
import { across, beside, locate, resultRounds, runRounds, singleRound, twins } from './viewer.js';
import { answer, checkpoint, listed, merged } from './testSupport.js';

const both = (step) => [listed(step, 0), listed(step, 1)];
const RUN = answer(
	[
		checkpoint('c1', 100, { identity_score: 0.5, samples: both(100) }),
		checkpoint('c2', 200, { identity_score: 0.61, identity_margin: 0.04, samples: [{ ...listed(200, 0), score: 0.7 }, listed(200, 1)] }),
		checkpoint('c3', 300),
		merged('m1', [100, 200], { samples: [{ ...listed(200, 1), path: 'samples/merged-1.png' }] })
	],
	{ start_samples: both(0) }
);
const PICKED = '000200-0.png';

test('a result opens on the rounds of its rows, then on the samples drawn before training', () => {
	const rounds = resultRounds(RUN);

	assert.deepEqual(rounds.map((round) => [round.id, round.label, round.score, round.margin, round.best]), [
		['m1', 'Merged', '', '', false],
		['c2', 'Step 200', '0.61', '± 0.04', true],
		['c1', 'Step 100', '0.50', '', false],
		['start', 'Before training', '', '', false]
	]);
	assert.deepEqual(rounds.map((round) => round.choosable), [true, true, true, false]);
	assert.deepEqual(resultRounds({ ...RUN, start_samples: undefined }).map(({ id }) => id), ['m1', 'c2', 'c1']);
});

test('only a checkpoint that can still be exported can be chosen from the viewer', () => {
	const gone = answer([checkpoint('c1', 100, { samples: both(100), exportable: false }), checkpoint('c2', 200, { samples: both(200) })]);

	assert.deepEqual(resultRounds(gone).map(({ id, choosable }) => [id, choosable]), [['c2', true], ['c1', false]]);
	assert.deepEqual(resultRounds({ ...gone, state: 'exporting' }).map(({ choosable }) => choosable), [false, false]);
});

test('an opened sample gives its checkpoint, its prompt and the other samples of that checkpoint', () => {
	const found = locate(resultRounds(RUN), PICKED);

	assert.equal(found.round.id, 'c2');
	assert.deepEqual(found.cell, { name: PICKED, key: '0:1', prompt: 'ann woman, smiling', score: '0.70' });
	assert.deepEqual(found.round.cells.map(({ name }) => name), [PICKED, '000200-1.png']);
	assert.equal(locate(resultRounds(RUN), 'gone.png'), null);
});

test('left and right go round the samples of one checkpoint', () => {
	const rounds = resultRounds(RUN);

	assert.equal(beside(rounds, PICKED, 1), '000200-1.png');
	assert.equal(beside(rounds, '000200-1.png', 1), PICKED);
	assert.equal(beside(rounds, PICKED, -1), '000200-1.png');
	assert.equal(beside(rounds, 'gone.png', 1), 'gone.png');
});

test('up and down keep the same prompt and seed, pass over a checkpoint without it, and stop at the ends', () => {
	const rounds = resultRounds(RUN);

	assert.equal(across(rounds, PICKED, 1), '000100-0.png');
	assert.equal(across(rounds, '000100-0.png', 1), '000000-0.png');
	assert.equal(across(rounds, '000000-0.png', 1), '000000-0.png');
	assert.equal(across(rounds, PICKED, -1), PICKED);
	assert.equal(across(rounds, '000200-1.png', -1), 'merged-1.png');
	assert.equal(across(rounds, 'gone.png', 1), 'gone.png');
});

test('the list of checkpoints shows the same picture of each, and none where it was not drawn', () => {
	assert.deepEqual(twins(resultRounds(RUN), PICKED).map(({ round, name, current }) => [round.label, name, current]), [
		['Merged', null, false],
		['Step 200', PICKED, true],
		['Step 100', '000100-0.png', false],
		['Before training', '000000-0.png', false]
	]);
	assert.deepEqual(twins(resultRounds(RUN), 'gone.png'), []);
});

test('an image added to refine a score is another picture than the first of its prompt', () => {
	const extra = { path: 'samples/000200-3.png', prompt_index: 0, seed: 1000004 };
	const rounds = resultRounds(answer([checkpoint('c1', 100, { samples: both(100) }), checkpoint('c2', 200, { samples: [...both(200), extra] })]));

	assert.deepEqual(twins(rounds, '000200-3.png').map(({ name }) => name), ['000200-3.png', null]);
	assert.equal(across(rounds, '000200-3.png', 1), '000200-3.png');
});

test('the samples of a run in progress open on their step, newest first, with the prompt of the run or their own', () => {
	const drawn = [
		{ step: 0, name: 'a0.png', index: 0, prompt: '' },
		{ step: 100, name: 'a1.png', index: 0, prompt: '' },
		{ step: 100, name: 'b1.png', index: 1, prompt: '' },
		{ step: 100, name: 'free-0.png', prompt: 'zxq asleep' },
		{ step: 100, name: 'free-1.png', prompt: 'zxq asleep' },
		{ step: 200, name: 'free-2.png', prompt: 'zxq asleep' }
	];
	const rounds = runRounds(drawn, { samples: { prompts: ['zxq smiling', 'zxq standing'] } });

	assert.deepEqual(rounds.map(({ label, cells }) => [label, cells.map(({ name, prompt }) => [name, prompt])]), [
		['Step 200', [['free-2.png', 'zxq asleep']]],
		['Step 100', [['a1.png', 'zxq smiling'], ['b1.png', 'zxq standing'], ['free-0.png', 'zxq asleep'], ['free-1.png', 'zxq asleep']]],
		['Before training', [['a0.png', 'zxq smiling']]]
	]);
	assert.equal(across(rounds, 'free-2.png', 1), 'free-0.png');
	assert.equal(across(rounds, 'free-1.png', -1), 'free-1.png');
	assert.equal(across(rounds, 'a1.png', 1), 'a0.png');
	assert.ok(rounds.every(({ choosable }) => !choosable));
});

test('an image alone has nothing beside it', () => {
	const rounds = singleRound('Test · Step 200', '/file/1');

	assert.equal(locate(rounds, '/file/1').round.label, 'Test · Step 200');
	assert.equal(beside(rounds, '/file/1', 1), '/file/1');
	assert.equal(across(rounds, '/file/1', 1), '/file/1');
});
