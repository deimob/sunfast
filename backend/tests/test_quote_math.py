import pytest

from services.quotes import price_from_costs


@pytest.mark.parametrize(
    ("costs_pesos", "margin_bps", "expected_pesos"),
    [
        ([64000, 66000, 68000], 1200, 75000),  # exact: 66,000 / 0.88
        ([42000, 44000, 46000], 1200, 50000),  # exact: 44,000 / 0.88
        ([64000, 66000, 90000], 1200, 83334),  # 83,333.33 rounds up, never down
        ([100, 100, 100], 1200, 114),  # 113.63 rounds up
        ([1000], 0, 1000),  # no margin: the average itself
        ([100, 200], 5000, 300),  # average 150 / 0.5
    ],
)
def test_price_is_the_average_cost_over_one_minus_margin_rounded_up(
    costs_pesos, margin_bps, expected_pesos
):
    costs_cents = [pesos * 100 for pesos in costs_pesos]

    assert price_from_costs(costs_cents, margin_bps) == expected_pesos * 100
