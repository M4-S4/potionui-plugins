import { test } from 'node:test';
import assert from 'node:assert/strict';
import { openRunSignal } from './socket.js';

function fakeSockets() {
	const opened = [];
	return {
		opened,
		create: (url) => {
			const socket = { url, closed: 0, onmessage: null, close() { this.closed += 1; } };
			opened.push(socket);
			return socket;
		}
	};
}

const settle = () => new Promise((resolve) => setImmediate(resolve));
const message = (body) => ({ data: typeof body === 'string' ? body : JSON.stringify(body) });

function open(options) {
	const sockets = fakeSockets();
	const signals = [];
	const close = openRunSignal({
		getTicket: async () => ({ ok: true, data: { ticket: 'a b/c', expires_in: 30 } }),
		location: { protocol: 'https:', host: 'example.test:7680' },
		createSocket: sockets.create,
		runId: 'r1',
		onSignal: () => signals.push('poll'),
		...options
	});
	return { sockets, signals, close };
}

test('the socket of the plugin is opened with a ticket of the session, on the host of the page', async () => {
	const secure = open();
	const plain = open({ location: { protocol: 'http:', host: 'example.test' } });
	await settle();

	assert.deepEqual(secure.sockets.opened.map((socket) => socket.url), ['wss://example.test:7680/ws/plugins/lora-trainer?ticket=a%20b%2Fc']);
	assert.deepEqual(plain.sockets.opened.map((socket) => socket.url), ['ws://example.test/ws/plugins/lora-trainer?ticket=a%20b%2Fc']);
});

test('a message about the run asks for a poll, any other message is ignored', async () => {
	const { sockets, signals } = open();
	await settle();
	const [socket] = sockets.opened;

	socket.onmessage(message({ run: { id: 'r1', state: 'training' }, event: null }));
	socket.onmessage(message({ run: { id: 'r2' }, event: null }));
	socket.onmessage(message('pong'));
	socket.onmessage(message({ event: {} }));
	socket.onmessage(message('null'));

	assert.deepEqual(signals, ['poll']);
});

test('without a ticket no socket is opened', async () => {
	for (const answer of [{ ok: false, error: { code: 'forbidden' } }, { ok: true, data: { ticket: '' } }, { ok: true, data: { ticket: 5 } }, { ok: true, data: null }]) {
		const { sockets } = open({ getTicket: async () => answer });
		await settle();
		assert.deepEqual(sockets.opened, [], JSON.stringify(answer));
	}
});

test('closing before the ticket arrives opens nothing, closing after closes the socket once', async () => {
	const early = open();
	early.close();
	await settle();
	assert.deepEqual(early.sockets.opened, []);

	const late = open();
	await settle();
	late.close();
	late.close();
	assert.equal(late.sockets.opened[0].closed, 1);
});
