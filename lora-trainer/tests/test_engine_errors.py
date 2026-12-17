import pytest
import torch

from engine.errors import ERROR_CLASSES, EngineError, classify


def test_the_seven_classes_of_the_protocol_are_the_only_ones():
    assert ERROR_CLASSES == ("out_of_memory", "data", "weights", "config", "core_contract", "numeric", "internal")
    with pytest.raises(ValueError, match="unknown"):
        EngineError("unknown", "no such class")


def test_an_engine_error_carries_its_class_its_message_and_its_detail():
    error = EngineError("data", "caption of 0007.png is empty", detail={"file": "0007.png"})
    assert (error.error_class, error.message, error.detail) == ("data", "caption of 0007.png is empty", {"file": "0007.png"})
    assert str(error) == "caption of 0007.png is empty"
    assert error.as_event() == {"class": "data", "message": "caption of 0007.png is empty", "detail": {"file": "0007.png"}}


def test_classify_keeps_an_engine_error_as_it_is():
    error = EngineError("weights", "file is missing")
    assert classify(error) is error


def test_classify_names_an_out_of_memory_error_of_torch():
    found = classify(torch.OutOfMemoryError("CUDA out of memory. Tried to allocate 2.00 GiB"))
    assert found.error_class == "out_of_memory"
    assert "Tried to allocate 2.00 GiB" in found.message


def test_classify_calls_anything_else_internal_and_keeps_its_type_in_the_detail():
    found = classify(KeyError("layers"))
    assert found.error_class == "internal"
    assert found.detail["type"] == "KeyError"
    assert "layers" in found.message
