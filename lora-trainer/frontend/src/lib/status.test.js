import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isAdmin, readStatus, statusNotice } from './status.js';

const AVAILABLE = { can_train: true, training: { available: true, reason: '', families: ['moss-image'] } };

test('only the account the app calls an administrator is one', () => {
	assert.equal(isAdmin({ account_type: 'ADMIN' }), true);
	assert.deepEqual([{ account_type: 'USER' }, { account_type: 'admin' }, {}, null, undefined].map(isAdmin), [false, false, false, false, false]);
});

test('the status keeps whether the user may train and whether training is open', () => {
	assert.deepEqual(readStatus(AVAILABLE), { canTrain: true, available: true, reason: '' });
	assert.deepEqual(readStatus({ can_train: false, training: { available: false, reason: 'Not validated on 9.9.9' } }), {
		canTrain: false,
		available: false,
		reason: 'Not validated on 9.9.9'
	});
});

test('a status with missing or odd fields reads as closed', () => {
	const closed = { canTrain: false, available: false, reason: '' };

	assert.deepEqual(readStatus(null), closed);
	assert.deepEqual(readStatus({ can_train: 'yes', training: { available: 1, reason: 3 } }), closed);
});

test('a user who may not train is told so before anything about the server', () => {
	assert.deepEqual(statusNotice({ canTrain: false, available: true, reason: '' }), {
		tone: 'danger',
		text: 'You are not allowed to train on this server'
	});
});

test('open training says so, closed training gives the reason of the server', () => {
	assert.deepEqual(statusNotice(readStatus(AVAILABLE)), { tone: 'success', text: 'Training is available on this server' });
	assert.deepEqual(statusNotice({ canTrain: true, available: false, reason: 'Not validated on 9.9.9' }), {
		tone: 'warning',
		text: 'Not validated on 9.9.9'
	});
	assert.deepEqual(statusNotice({ canTrain: true, available: false, reason: '' }), {
		tone: 'warning',
		text: 'Training is not available on this server'
	});
});
