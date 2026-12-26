function quietly(action, fallback) {
	try {
		return action();
	} catch {
		return fallback;
	}
}

export function storedText(prefix) {
	return {
		read: (storage, name) => quietly(() => storage.getItem(prefix + name), null),
		write: (storage, name, text) => quietly(() => storage.setItem(prefix + name, text)),
		forget: (storage, name) => quietly(() => storage.removeItem(prefix + name))
	};
}
