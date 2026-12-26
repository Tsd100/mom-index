import json
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import requests
from mom_index import sample_insights, nas_runtime
from mom_index.analyzer import index_calculator as calc
from mom_index.analyzer.llm_analyzer import analyze_post
from mom_index.collectors import guba_collector as guba
from mom_index.provenance import build_definition, digest, now_local


def proof(run):
    return dict(schema_version=2, mock_excluded=True, run_id=run,
                definition=build_definition(), finished_at=now_local().isoformat())


class QualityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        override = patch.object(calc, 'DATA_DIR', tmp.name)
        override.start()
        self.addCleanup(override.stop)

    def test_legacy_is_not_copied(self):
        old = dict(date='2020-01-01', source='real', provenance=proof('old'), sectors={})
        calc.save_history({'records':[old]})
        for run in ('a','b'):
            calc.add_record({}, {}, provenance=proof(run))
        self.assertEqual(len(calc.load_history()['records']), 2)
        self.assertNotIn('2020-01-01', (self.root/'production/history.json').read_text())

    def test_failed_attempt_keeps_success(self):
        for run, status, score in [('a','ok',44), ('b','collection_failed',None)]:
            calc.add_record({'gold':dict(index=score,quality=dict(status=status))}, {}, provenance=proof(run))
        self.assertEqual(calc.load_history()['records'][0]['sectors']['gold']['index'],44)

    def test_partial_market(self):
        rows = [dict(date='2020-01-02',open=1,close=2)]
        market = dict(fetched_at=now_local().isoformat(),adjustment='qfq',
                      instruments={'518880':dict(rows=rows, rows_hash=digest(rows))})
        market['dataset_id'] = digest(market)
        (self.root/'market_history.json').write_text(json.dumps(market))
        status = calc.get_dashboard_data()['market_status']
        self.assertEqual(status['status'],'partial')
        self.assertEqual(status['sectors']['gold']['latest'],'2020-01-02')
        self.assertEqual(status['sectors']['chip']['status'],'missing')

    def test_windows_are_independent(self):
        now = now_local()
        rows = [dict(id=str(i), platform='guba', title='请问可以买吗',
                     date=(now-timedelta(hours=h)).isoformat())
                for i,h in enumerate([6]*29+[72,168,169])]
        results = [analyze_post(p,'gold') for p in rows]
        windows = sample_insights.window_scores(rows+rows, results, {'collection_status':'ok'}, now)
        self.assertEqual([windows[k]['count'] for k in ('24','72','168')],[29,30,31])
        self.assertIsNone(windows['24']['score'])
        self.assertIsNotNone(windows['72']['score'])
        failed = sample_insights.window_scores(rows, results, {'collection_status':'failed'},now)
        self.assertIsNone(failed['168']['score'])

    def test_only_timeout_retries(self):
        with patch.object(guba,'SECTORS',{'gold':{'name':'黄金','code':'of518880'}}), \
             patch.object(guba._ad,'sleep_like_human'), patch.object(guba.time,'sleep'), \
             patch.object(guba,'fetch_board',side_effect=[requests.Timeout(), 'ok']) as fetch, \
             patch.object(guba,'parse_posts',return_value=[{'id':'1'}]):
            report = {}
            guba.collect_all(1,report)
            self.assertEqual(fetch.call_count,2)
            self.assertEqual(report['gold']['status'],'ok')
            fetch.reset_mock(side_effect=True)
            fetch.side_effect=guba.IdentityChallengeError()
            guba.collect_all(1,report)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(report['gold']['status'],'failed')

    def test_runtime_reports_failed_attempt_even_when_snapshot_retained(self):
        dashboard = {'latest':{'sectors':{'gold':{'quality':{'status':'ok'}}}},
                     'last_attempt':{'run_id':'b', 'selected_run_id':'a',
                                     'identity_challenge':True,'quality':{'gold':'collection_failed'}}}
        with patch.object(nas_runtime,'fetch_market',return_value={}), \
             patch.object(nas_runtime,'run_pipeline',return_value=dashboard):
            result = nas_runtime.collect_once(self.root,self.root/'public')
        self.assertEqual(result['status'],'failed')
        self.assertEqual(result['valid_sectors'],0)
        self.assertEqual(result['snapshot_windows'], {'24':0, '72':0, '168':0})
        self.assertTrue(result['retained_snapshot'])
        self.assertTrue(result['identity_challenge'])

    def test_challenge_pauses_source(self):
        with patch.object(guba,'SECTORS',dict(list(guba.SECTORS.items())[:2])), \
             patch.object(guba._ad,'sleep_like_human'), \
             patch.object(guba,'fetch_board',side_effect=guba.IdentityChallengeError()) as fetch:
            report = {}
            guba.collect_all(1,report)
            self.assertEqual(fetch.call_count,1)
            self.assertEqual(len(report),2)
            self.assertTrue(all(s['status']=='failed' for s in report.values()))

    def test_display_prices_isolated_and_crosschecked(self):
        from mom_index.market_data import fetch_display_daily, add_display_prices
        from unittest.mock import Mock
        tx, em = Mock(), Mock()
        tx.json.return_value = {'data':{'sz159992':{'day':[['2026-03-01','1','2']]}}}
        node = dict(code='159992',market=0,klines=['2026-03-01,1,2'])
        em.json.return_value = {'data':node}
        with patch('mom_index.market_data.requests.get',side_effect=[tx,em]*3):
            supplement = fetch_display_daily('159992')
            node['klines'] = ['2026-03-01,1,3']
            with self.assertRaises(ValueError):
                fetch_display_daily('159992')
            node['code'] = '159993'
            with self.assertRaises(ValueError):
                fetch_display_daily('159992')
        view = dict(instruments={'test':dict(etf='159992')},market_status={},price_history={})
        add_display_prices(view,{'159992':supplement},now_local())
        self.assertEqual(view['price_history']['test'][0]['price'],2)
        self.assertEqual(view['market_status']['sectors']['test']['source'],'eastmoney_fqt1')
        view['price_history']['test'][0]['price']=7
        add_display_prices(view,{'159992':supplement},now_local())
        self.assertEqual(view['price_history']['test'][0]['price'],7)

    def test_ordinary_prices_are_display_only(self):
        from mom_index import market_data as md
        raw = {'qt': {'sz159992': ['0', 'ETF', '159992']}, 'day': [['2026-03-02', '1', '2']]}
        with self.assertRaises(ValueError):
            md.ordinary_display('159992', raw, '2026-03-03')
        with patch.object(md, 'SECTORS', {'drug': {'etf': '159992'}}), \
             patch.object(md, 'fetch_daily', side_effect=[md.MissingAdjusted(raw),
                 [dict(date='2026-03-02', open=1, close=2)]]), \
             patch.object(md, 'fetch_display_daily', side_effect=requests.Timeout()):
            market = md.fetch_market(self.root)
            self.assertNotIn('159992', market['instruments'])
            self.assertIn('159992', market['failures'])
            prices = market['display_prices']
            view = dict(instruments=md.SECTORS, market_status={}, price_history={})
            md.add_display_prices(view, prices, now_local())
            self.assertEqual('raw', view['market_status']['sectors']['drug']['adjustment'])
            prices['159992']['rows'][0]['close'] = 9
            view['price_history'].clear()
            with self.assertRaises(ValueError):
                md.add_display_prices(view, prices, now_local())
        raw['qt']['sz159992'][2] = '159993'
        with self.assertRaises(ValueError):
            md.ordinary_display('159992', raw, '2026-03-02')

    def test_adaptive_sampling_boundaries_and_identity(self):
        from os import environ
        now = now_local()
        old = [dict(id=str(i), list_updated_at=(now-timedelta(days=8)).isoformat()) for i in range(30)]
        self.assertFalse(guba.beyond_windows(old[:29], now))
        self.assertFalse(guba.beyond_windows(old+[{}], now))
        self.assertFalse(guba.beyond_windows(old+[dict(list_updated_at=now.isoformat())], now))
        with patch.dict(environ, GUBA_ADAPTIVE='0'):
            baseline = build_definition()['id']
        with patch.dict(environ, GUBA_ADAPTIVE='1'), \
             patch.object(guba, 'SECTORS', {'gold': guba.SECTORS['gold']}), \
             patch.object(guba._ad, 'sleep_like_human'), patch.object(guba, 'fetch_board') as fetch, \
             patch.object(guba, 'parse_posts', return_value=old):
            report = {}
            self.assertEqual(len(guba.collect_all(3, report)['gold']), 30)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(report['gold']['stop_reason'], 'outside_168h')
        with patch.dict(environ, GUBA_ADAPTIVE='1'):
            self.assertNotEqual(baseline, build_definition()['id'])

    def test_verified_replay_windows(self):
        import sqlite3
        from mom_index.replay import replay, sha
        from mom_index.provenance import prepare_posts
        db=self.root/'archive.db'
        run=proof('sample')
        posts=[dict(id=str(i),title='新手请教',platform='guba',date=(now_local()-timedelta(hours=i+1)).isoformat()) for i in range(40)]
        with sqlite3.connect(db) as con:
            con.execute('CREATE TABLE raw_posts (id INTEGER PRIMARY KEY, collected_at TEXT, sector TEXT, platform TEXT, raw TEXT, run_id TEXT)')
            con.executemany('INSERT INTO raw_posts VALUES (?,?,?,?,?,?)',[(i,run['finished_at'],'gold','guba',json.dumps(p),'sample') for i,p in enumerate(posts)])
        con.close()
        original=sha(db)
        _,quality=prepare_posts(posts,now_local())
        quality['collection_status']='ok'
        runs=self.root/'runs'
        runs.mkdir()
        (runs/'sample.json').write_text(json.dumps(dict(provenance=run,quality={'gold':quality})))
        out=replay(db,self.root/'offline',runs)
        result=json.loads((out/'history.json').read_text())['records'][0]
        self.assertEqual(result['source'],'reconstructed')
        scores=result['sectors']['gold']['window_scores']
        self.assertIsNone(scores['24']['score'])
        self.assertIsNotNone(scores['72']['score'])
        self.assertEqual(scores['168']['count'],40)
        self.assertEqual(sha(db),original)
