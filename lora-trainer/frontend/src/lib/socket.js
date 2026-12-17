import { SOCKET_PATH } from './client.js';

const SECURE = 'https:';

function socketUrl(location, ticket) {
	const scheme = location.protocol === SECURE ? 'wss' : 'ws';
	return `${scheme}://${location.host}${SOCKET_PATH}?ticket=${encodeURIComponent(ticket)}`;
}

function runIdOf(text) {
	try {
		return JSON.parse(text).run.id;
	} catch {
		return null;
	}
}

export function openRunSignal({ getTicket, location, createSocket, runId, onSignal }) {
	let socket = null;
	let closed = false;
	getTicket().then((result) => {
		const ticket = result.data?.ticket;
		if (closed || typeof ticket !== 'string' || !ticket) return;
		socket = createSocket(socketUrl(location, ticket));
		socket.onmessage = (message) => {
			if (runIdOf(message.data) === runId) onSignal();
		};
	});
	return () => {
		if (closed) return;
		closed = true;
		socket?.close();
	};
}
