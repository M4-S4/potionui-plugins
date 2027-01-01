<script>
	let { name, size = 'h-4 w-4' } = $props();

	const PATHS = {
		back: 'M15 6l-6 6 6 6',
		check: 'M5 12l5 5 9-10',
		close: 'M6 6l12 12M18 6L6 18',
		cube: 'M12 3l8 4.500v9L12 21l-8-4.500v-9zM4 7.500l8 4.500 8-4.500M12 12v9',
		down: 'M6 9l6 6 6-6',
		forward: 'M9 6l6 6-6 6',
		image: 'M5 5h14a2 2 0 012 2v10a2 2 0 01-2 2H5a2 2 0 01-2-2V7a2 2 0 012-2zM3 16l5-5 5 5 3-3 5 4',
		minus: 'M5 12h14',
		more: 'M12 5v.01M12 12v.01M12 19v.01',
		play: 'M7 4l13 8-13 8z',
		plus: 'M12 5v14M5 12h14',
		search: 'M17 11a6 6 0 11-12 0 6 6 0 0112 0zM20 20l-4.500-4.500',
		zoom: 'M17 11a6 6 0 11-12 0 6 6 0 0112 0zM20 20l-4.500-4.500M11 8.500v5M8.500 11h5',
		upload: 'M12 16V4M7 9l5-5 5 5M4 20h16'
	};
</script>

<svg class="shrink-0 {size}" viewBox="0 0 24 24" fill={name === 'play' ? 'currentColor' : 'none'} stroke="currentColor" stroke-width={name === 'more' ? 3 : 1.8} stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
	<path d={PATHS[name]} />
</svg>
