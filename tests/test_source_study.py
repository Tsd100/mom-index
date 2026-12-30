import json
import unittest
from datetime import datetime
from unittest.mock import patch

from mom_index import source_study as source
from mom_index.provenance import SHANGHAI
from mom_index.window_study import BASE_RULE, BASE_DEFINITION, holdout


class SourceStudyTests(unittest.TestCase):
    def test_matching_board_and_deduplication(self):
        now = datetime(2026,12,30,15,tzinfo=SHANGHAI)
        post = dict(platform='guba', id='1', title='请问最近怎么样',
                    list_updated_at='2026-12-29 12:00',
                    url='https://guba.eastmoney.com/news,sh516160,1.html')
        self.assertTrue(source.home(post,'516160'))
        self.assertFalse(source.home(post,'516090'))
        self.assertFalse(source.home(dict(post,url='/news,yyhd,1.html'),'516160'))
        self.assertEqual(source.measure([post,post],'new_energy',now),[0,1,1])

    def test_full_date_reference_excludes_notices_and_events(self):
        row = dict(stockbar_code='sz159731',post_id=7,post_type=0,
                   post_title='评论',post_last_time='2025-12-29 12:00:00')
        html = 'var article_list='+json.dumps(dict(re=[row,dict(row,post_type=3),
                                                      dict(row,stockbar_code='yyhd')]))
        posts = source.exchange_discussion(html, '159731')
        self.assertEqual(len(posts),1)
        self.assertEqual(source.measure(posts,'petrochemical',
                         datetime(2026,12,30,tzinfo=SHANGHAI)),[0,0,0])

    def test_challenge_stops_survey(self):
        with patch.object(source,'collect',side_effect=source.IdentityChallengeError()) as fetch:
            self.assertEqual(source.survey()['status'],'paused_identity_challenge')
            fetch.assert_called_once()

    def test_holdout_no_backfill_and_definition_lock(self):
        proof = dict(run_id='x',schema_version=2,mock_excluded=True,
                     definition=dict(id=BASE_DEFINITION))
        old = dict(date='2026-12-29',provenance=proof,source='real')
        latest = dict(old,date='2026-12-30')
        rebuilt = dict(latest,source='reconstructed',
                       audit=dict(original_run_verified=True,original_provenance=proof))
        self.assertEqual(holdout([], [old], BASE_RULE),[])
        self.assertEqual(holdout([rebuilt],[old,latest],BASE_RULE),[rebuilt])
        with self.assertRaises(ValueError):
            holdout([], [latest],BASE_RULE)
        with self.assertRaises(ValueError):
            holdout([], [old],'changed')
        with self.assertRaises(ValueError):
            holdout([], [dict(latest,provenance=dict(proof,definition=dict(id='new')))],BASE_RULE)

