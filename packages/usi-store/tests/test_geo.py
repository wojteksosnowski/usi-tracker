import pytest
from usi_store.geo import distance_km

WARSZAWA = (52.2297, 21.0122)
KRAKOW = (50.0647, 19.9450)
GDANSK = (54.3520, 18.6466)
WROCLAW = (51.1079, 17.0385)
POZNAN = (52.4064, 16.9252)


def test_warszawa_krakow_matches_published_value():
    assert distance_km(*WARSZAWA, *KRAKOW) == pytest.approx(252, rel=0.01)


def test_gdansk_wroclaw_published_value():
    # published great-circle distance ~ 377 km
    assert distance_km(*GDANSK, *WROCLAW) == pytest.approx(377, rel=0.01)


def test_zero_distance():
    assert distance_km(*POZNAN, *POZNAN) == 0.0


def test_symmetry():
    assert distance_km(*WARSZAWA, *KRAKOW) == pytest.approx(distance_km(*KRAKOW, *WARSZAWA), abs=1e-9)


@pytest.mark.parametrize("a,b,old", [
    (WARSZAWA, KRAKOW, 251.97657791521866),
    (GDANSK, WROCLAW, 376.6030632830353),
    (POZNAN, WROCLAW, 144.59700156516192),
])
def test_equals_value_returned_by_former_api_utils(a, b, old):
    # literals recorded from python_worker.api.utils._calculate_distance before it was removed
    assert distance_km(*a, *b) == pytest.approx(old, rel=1e-12)
