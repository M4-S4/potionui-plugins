ERROR_CLASSES = ("out_of_memory", "data", "weights", "config", "core_contract", "numeric", "internal")


class EngineError(Exception):
    def __init__(self, error_class, message, detail=None):
        if error_class not in ERROR_CLASSES:
            raise ValueError(f"unknown error class {error_class!r}")
        super().__init__(message)
        self.error_class = error_class
        self.message = message
        self.detail = detail

    def as_event(self):
        return {"class": self.error_class, "message": self.message, "detail": self.detail}


def classify(exception):
    if isinstance(exception, EngineError):
        return exception
    import torch

    detail = {"type": type(exception).__name__}
    if isinstance(exception, torch.OutOfMemoryError):
        return EngineError("out_of_memory", str(exception), detail)
    return EngineError("internal", str(exception) or type(exception).__name__, detail)
