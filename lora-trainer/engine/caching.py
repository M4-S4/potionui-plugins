import logging

from .cache import TensorCache

logger = logging.getLogger(__name__)


class CachedEntries:
    def __init__(self, label, folder, keys, journal):
        self.store = TensorCache(folder)
        self.keys = keys
        self.journal = journal
        self.entries = {name: self.store.get(key) for name, key in keys.items()}
        self.missing = [name for name, entry in self.entries.items() if entry is None]
        logger.info("%s cache: %d of %d entries to compute", label, len(self.missing), len(self.entries))
        journal.count(0, len(self.missing))

    def fill(self, compute, between):
        for done, name in enumerate(self.missing, 1):
            between()
            self.entries[name] = compute(name)
            self.store.put(self.keys[name], self.entries[name])
            self.journal.count(done, len(self.missing))
