import { readRecipes } from './datasetForm.js';
import { textOf } from './values.js';

const NOT_ALLOWED = 'You are not allowed to train on this server';
const UNAVAILABLE = 'Training is not available on this server';
const ADMIN = 'ADMIN';

export function isAdmin(user) {
	return user?.account_type === ADMIN;
}

export function readStatus(data) {
	const training = data?.training;
	return {
		canTrain: data?.can_train === true,
		available: training?.available === true,
		reason: textOf(training?.reason),
		recipes: readRecipes(data?.recipes)
	};
}

export function statusNotice(status) {
	if (!status.canTrain) return { tone: 'danger', text: NOT_ALLOWED };
	if (status.available) return null;
	return { tone: 'warning', text: status.reason || UNAVAILABLE };
}
