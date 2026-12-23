export function createClock(period) {
	let now = $state(Date.now());

	$effect(() => {
		const ticking = setInterval(() => (now = Date.now()), period);
		return () => clearInterval(ticking);
	});

	return {
		get now() {
			return now;
		}
	};
}
