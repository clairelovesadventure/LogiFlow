import pytest

from dita import structurally_complete


@pytest.mark.parametrize("events, orders, covered, unresolved, expected", [
    (2, 2, 2, 0, True),
    (0, 2, 2, 0, False),
    (1, 0, 0, 0, False),
    (1, 2, 0, 0, False),
    (1, 2, 1, 0, False),
    (1, 2, 2, 1, False),
])
def test_structure(events, orders, covered, unresolved, expected):
    assert structurally_complete(events=events, orders=orders, covered=covered,
                                 unresolved=unresolved) is expected
