import unittest
from copy import deepcopy

from mom_index.provenance import digest
from mom_index.window_study import compare, last_before_open, supplemental_bars
from test_research import market_fixture, sample_record, stamp_market


class WindowStudyTests(unittest.TestCase):
    def test_weekend_uses_last_signal_without_falling_back(self):
        data = [dict(date='2026-10-'+day) for day in ('16','17','18','19')]
        self.assertEqual(last_before_open(data,['2026-10-16','2026-10-19']), [data[2]])

    def test_comparison_keeps_strict_inputs_separate(self):
        market = market_fixture()
        record = sample_record()
        node = record['sectors']['gold']
        node['quality']['collection_status'] = 'ok'
        node['window_scores'] = {h:dict(version='snapshot-window-v1',count=30,status='ok',score=15)
                                 for h in ('24','72','168')}
        rows = market['instruments'].pop('518880')['rows']
        stamp_market(market)
        before = deepcopy(market)
        result = compare([record], market, {'518880':{r['date']:r for r in rows}}, 1)
        self.assertEqual(result['strict']['matched']['sessions'],0)
        self.assertEqual(result['sensitivity']['matched']['sessions'],1)
        self.assertEqual(result['sensitivity']['matched']['strategy_pct'][72],
                         result['sensitivity']['matched']['hold_pct'])
        self.assertEqual(market,before)
        node['window_scores']['24']['count'] = 29
        self.assertEqual(compare([record], before, {}, 1)['strict']['matched']['pairs'],0)

    def test_no_raw_stitching_or_internal_gaps(self):
        m = market_fixture()
        rows = m['instruments'].pop('518880')['rows']
        dates = [r['date'] for r in rows]
        node = dict(etf='518880',source='eastmoney_fqt1',adjustment='qfq',
                    checked_close=rows[-1]['close'],rows=rows,rows_hash=digest(rows))
        m['display_prices'] = {'518880':node}
        self.assertEqual(list(supplemental_bars(stamp_market(m), dates[2:])['518880']),dates[2:])
        node['adjustment']='raw'
        self.assertEqual(supplemental_bars(stamp_market(m), dates),{})
        node['adjustment']='qfq'
        node['checked_close']+=1
        self.assertEqual(supplemental_bars(stamp_market(m), dates),{})
        node['checked_close']-=1
        rows.pop(2)
        node['rows_hash']=digest(rows)
        self.assertEqual(supplemental_bars(stamp_market(m), dates),{})
        node['rows_hash']='bad'
        with self.assertRaises(ValueError):
            supplemental_bars(stamp_market(m),dates)

