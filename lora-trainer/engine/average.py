from contextlib import contextmanager

import torch


class WeightAverage:
    def __init__(self, injection, decay):
        self.injection = injection
        self.decay = decay
        self.updates = 0
        self.tensors = [parameter.detach().clone() for parameter in injection.parameters()]
        self.swapped = False

    def update(self):
        self.updates += 1
        weight = (1 - self.decay) / (1 - self.decay**self.updates)
        with torch.no_grad():
            for tensor, parameter in zip(self.tensors, self.injection.parameters()):
                tensor.lerp_(parameter, weight)

    def _swap(self):
        with torch.no_grad():
            for tensor, parameter in zip(self.tensors, self.injection.parameters()):
                held = parameter.clone()
                parameter.copy_(tensor)
                tensor.copy_(held)
        self.swapped = not self.swapped

    @contextmanager
    def shown(self):
        self._swap()
        try:
            yield
        finally:
            self._swap()

    def states(self):
        current = self.injection.state_dict()
        with self.shown():
            other = self.injection.state_dict()
        return (current, other) if self.swapped else (other, current)

    def restore(self, averaged, updates):
        with self.shown():
            self.injection.load_state_dict(averaged)
        self.updates = updates
