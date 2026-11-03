"""m.vps.plan_price: per-month normalization and catalog promotions."""
import pytest

from m.vps import plan_price

_SCALE = 100_000_000


def _row(mode, euros, interval=1, promotions=(), phase=1, capacity='renew'):
    return {'mode': mode, 'phase': phase, 'capacities': [capacity],
            'interval': interval, 'intervalUnit': 'month',
            'price': int(euros * _SCALE), 'promotions': list(promotions)}


def _plan(*rows):
    return {'planCode': 'vps-x', 'pricings': list(rows)}


class TestPlanPrice:

    def test_no_promotion(self):
        out = plan_price(_plan(_row('default', 4.49)), 'default')
        assert out == {'price': pytest.approx(4.49), 'list': pytest.approx(4.49), 'promo': None}

    def test_missing_mode_is_none(self):
        assert plan_price(_plan(_row('default', 4.49)), 'upfront12') is None

    def test_installation_row_ignored(self):
        plan = _plan(_row('default', 9, phase=0, capacity='installation'), _row('default', 4.49))
        assert plan_price(plan, 'default')['list'] == pytest.approx(4.49)

    def test_twelve_month_total_normalized(self):
        out = plan_price(_plan(_row('upfront12', 52.44, interval=12)), 'upfront12')
        assert out['list'] == pytest.approx(4.37)

    def test_promotion_total_used(self):
        promo = {'type': 'forced_amount', 'total': {'value': 2 * _SCALE}, 'name': 'P'}
        out = plan_price(_plan(_row('default', 4.49, promotions=[promo])), 'default')
        assert out['price'] == pytest.approx(2.0)
        assert out['list'] == pytest.approx(4.49)
        assert out['promo'] is promo

    def test_percentage_without_total(self):
        promo = {'type': 'percentage', 'value': 50}
        out = plan_price(_plan(_row('upfront12', 48, interval=12, promotions=[promo])), 'upfront12')
        assert out['price'] == pytest.approx(2.0)
        assert out['list'] == pytest.approx(4.0)

    def test_testing_promotion_skipped(self):
        promo = {'type': 'percentage', 'value': 50, 'isForTestingPurpose': True}
        out = plan_price(_plan(_row('default', 4, promotions=[promo])), 'default')
        assert out['price'] == pytest.approx(4.0)
        assert out['promo'] is None
