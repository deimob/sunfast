import pytest

from services.quotes import price_with_margin


@pytest.mark.parametrize(
    ("cost_cents", "margin_bps", "expected"),
    [
        (6_400_000, 1200, 7_168_000),
        (5, 1200, 6),  # 5.6 centavos rounds up
        (1, 1200, 1),  # 1.12 rounds down
        (100, 0, 100),
    ],
)
def test_price_is_cost_plus_margin_in_whole_centavos(cost_cents, margin_bps, expected):
    assert price_with_margin(cost_cents, margin_bps) == expected
