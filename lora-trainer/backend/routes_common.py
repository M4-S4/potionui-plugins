from fastapi import HTTPException

from .errors import TrainerError


def wrap(data):
    return {"success": True} if data is None else {"success": True, "data": data}


def refusal(status, code, message, items=()):
    detail = {"success": False, "error": code, "message": message}
    if items:
        detail["items"] = list(items)
    return HTTPException(status_code=status, detail=detail)


def refused(error: TrainerError):
    return refusal(error.status, error.code, error.message, error.items)


def answer(work):
    try:
        return wrap(work())
    except TrainerError as error:
        raise refused(error) from None
