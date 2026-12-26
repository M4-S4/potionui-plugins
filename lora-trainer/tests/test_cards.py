import pytest

from backend import cards


def test_the_card_the_measures_come_from_needs_the_measured_time():
    assert cards.time_factors(cards.REFERENCE) == [1, 1]


@pytest.mark.parametrize(("name", "slower"), [("GeForce RTX 3060", True), ("GeForce RTX 4090", False)])
def test_a_known_card_gets_a_range_on_the_right_side_of_the_measured_time(name, slower):
    least, most = cards.time_factors(name)

    assert least <= most
    assert (least > 1) if slower else (most < 1)


@pytest.mark.parametrize("name", [None, "GeForce RTX 4090 Laptop GPU", "Radeon RX 7900 XTX"])
def test_a_card_without_known_figures_gets_no_range(name):
    assert cards.time_factors(name) is None


@pytest.mark.parametrize("name", ["RTX PRO 6000 Blackwell Workstation Edition", "L40S", "A100-SXM4-80GB", "H100 80GB HBM3", "H200"])
def test_a_large_card_is_never_told_slower_than_the_measured_one(name):
    least, most = cards.time_factors(name)

    assert 0 < least <= most < 1


def test_the_name_of_a_card_is_read_without_its_maker():
    assert cards.short("NVIDIA GeForce RTX 4070 Ti") == cards.REFERENCE
    assert cards.short(None) is None
