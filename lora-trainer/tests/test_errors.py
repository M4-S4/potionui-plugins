import pytest
from backend.errors import Conflict, Forbidden, Invalid, NotFound, TrainerError


@pytest.mark.parametrize("kind, status", [(NotFound, 404), (Invalid, 400), (Forbidden, 403), (Conflict, 409)])
def test_each_error_carries_its_code_message_and_http_status(kind, status):
    error = kind("some_code", "Something went wrong")

    assert isinstance(error, TrainerError)
    assert (error.code, error.message, error.status) == ("some_code", "Something went wrong", status)
    assert str(error) == "Something went wrong"
    assert error.items == ()


def test_an_error_can_list_the_items_it_is_about():
    error = Invalid("empty_caption", "Some captions are empty", items=["a", "b"])

    assert error.items == ("a", "b")
