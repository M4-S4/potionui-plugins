export function createPoller(step, timers, delay) {
	let running = false;
	let again = false;
	let closed = false;
	let timer = null;

	async function poll() {
		if (closed) return;
		if (running) {
			again = true;
			return;
		}
		running = true;
		timers.clear(timer);
		const live = await step();
		running = false;
		if (closed) return;
		if (again) {
			again = false;
			poll();
		} else if (live) timer = timers.set(poll, delay);
	}

	return {
		poll,
		closed: () => closed,
		close() {
			closed = true;
			timers.clear(timer);
		}
	};
}
