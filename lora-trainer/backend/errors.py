class TrainerError(Exception):
    status = 500

    def __init__(self, code, message, items=()):
        super().__init__(message)
        self.code = code
        self.message = message
        self.items = tuple(items)


class NotFound(TrainerError):
    status = 404


class Invalid(TrainerError):
    status = 400


class Forbidden(TrainerError):
    status = 403


class Conflict(TrainerError):
    status = 409
