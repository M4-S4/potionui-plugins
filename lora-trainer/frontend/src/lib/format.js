const UNITS = ['B', 'KB', 'MB', 'GB', 'TB'];
const STEP = 1024;
const MINUTE = 60;
const HOUR = 60 * MINUTE;
const SERVER_TIME = /^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}):(\d{2})(\.\d+)?$/;

function amount(value) {
	return typeof value === 'number' && Number.isFinite(value) && value >= 0;
}

export function formatBytes(bytes) {
	if (!amount(bytes)) return '';
	if (bytes < STEP) return `${bytes} ${UNITS[0]}`;
	let unit = 0;
	let value = bytes;
	while (value >= STEP && unit < UNITS.length - 1) {
		value /= STEP;
		unit += 1;
	}
	return `${value.toFixed(1)} ${UNITS[unit]}`;
}

export function formatDuration(seconds) {
	if (!amount(seconds)) return '';
	const whole = Math.round(seconds);
	if (whole >= HOUR) return `${Math.floor(whole / HOUR)} h ${Math.floor((whole % HOUR) / MINUTE)} min`;
	if (whole >= MINUTE) return `${Math.floor(whole / MINUTE)} min ${whole % MINUTE} s`;
	return `${whole} s`;
}

export function serverTime(text) {
	const parts = SERVER_TIME.exec(text);
	if (!parts) return null;
	const [year, month, day, hours, minutes, seconds] = parts.slice(1, 7).map(Number);
	return new Date(Date.UTC(year, month - 1, day, hours, minutes, seconds));
}

export function eventTime(text) {
	const time = typeof text === 'string' ? new Date(text) : null;
	return time && !Number.isNaN(time.getTime()) ? time : null;
}

export function profileName(name) {
	if (typeof name !== 'string' || !name) return '';
	const words = name.replaceAll('_', ' ');
	return words[0].toUpperCase() + words.slice(1);
}

export function sampleProfileNote(samples) {
	const name = profileName(samples?.profile);
	return name ? `Samples drawn with the ${name} profile, ${samples.steps} steps each.` : '';
}
