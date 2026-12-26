import logging
import threading

from . import hardware
from .protocol import COUNT, MEMORY, PHASE, WARNING, EventWriter, Heartbeat

HEARTBEAT_SECONDS = 0.5

logger = logging.getLogger(__name__)


def higher(left, right):
    return right if left is None else left if right is None else max(left, right)


class Journal:
    def __init__(self, directory, device):
        self.directory = directory
        self.device = device
        self.events = EventWriter(directory)
        self.phase = None
        self.step = 0
        self.peaks = (None, None)
        self._closing = threading.Event()
        self._beating = threading.Thread(target=self._beat, daemon=True)

    def emit(self, event_type, **fields):
        return self.events.emit(event_type, **fields)

    def warn(self, message):
        logger.warning(message)
        self.emit(WARNING, message=message)

    def enter(self, phase):
        if self.phase is not None:
            self.note_memory()
        self.phase = phase
        logger.info("phase %s", phase)
        self.emit(PHASE, phase=phase)

    def count(self, done, total):
        self.emit(COUNT, phase=self.phase, done=done, total=total)

    def _raise_peaks(self, allocated, reserved):
        return higher(self.peaks[0], allocated), higher(self.peaks[1], reserved)

    def note_memory(self):
        reading = hardware.memory_reading(self.device)
        if reading is None:
            return
        self.peaks = self._raise_peaks(reading["peak_allocated_mb"], reading["peak_reserved_mb"])
        self.emit(MEMORY, phase=self.phase, step=self.step, **reading)
        hardware.reset_peaks(self.device)

    def highest_memory(self):
        return self._raise_peaks(*hardware.memory_peaks(self.device))

    def start_beating(self):
        self._beating.start()

    def close(self):
        self._closing.set()
        if self._beating.is_alive():
            self._beating.join()

    def _beat(self):
        heartbeat = Heartbeat(self.directory)
        while True:
            try:
                heartbeat.beat(self.phase, self.step)
            except OSError as error:
                logger.warning("heartbeat not written: %s", error)
            if self._closing.is_set():
                return
            self._closing.wait(HEARTBEAT_SECONDS)
