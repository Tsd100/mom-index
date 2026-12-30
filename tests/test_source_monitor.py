import json
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from mom_index.provenance import prepare_posts
from mom_index.source_monitor import attach, summarize
from mom_index.window_study import BASE_DEFINITION


class MonitorTests(unittest.TestCase):
    def test_aggregate_only_and_cutoff(self):
        at = datetime.fromisoformat('2026-12-30T17:00:00+08:00')
        posts = [dict(title='今天这只基金怎么样', platform='guba', id=str(i),
                      list_updated_at='2026-12-30 15:00',
                      url=f'https://guba.eastmoney.com/news,{board},{i}.html')
                 for i, board in enumerate(['sh516160','yyhd'])]
        q = prepare_posts(posts,at)[1]
        q.update(collection_status='ok')
        record = dict(source='real',date='2026-12-30', sectors={'new_energy':dict(quality=q)},
                      provenance=dict(schema_version=2, mock_excluded=True, run_id='test',
                                      finished_at=at.isoformat(), definition=dict(id=BASE_DEFINITION,
                                      sectors={'new_energy':dict(code='of516160',etf='516160')})))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'production').mkdir()
            (root/'production/history.json').write_text(json.dumps({'records':[
                dict(record,date='2026-12-29'),record]}),encoding='utf8')
            db = sqlite3.connect(root/'raw_posts.db')
            db.execute('CREATE TABLE raw_posts(id INTEGER PRIMARY KEY, sector TEXT, run_id TEXT, raw TEXT)')
            db.executemany('INSERT INTO raw_posts(sector,run_id,raw) VALUES (?,?,?)',
                           [('new_energy','test',json.dumps(p)) for p in posts])
            db.commit()
            db.close()
            data = summarize(root,record)
            self.assertEqual(data['days'],1)
            self.assertEqual(data['rows']['new_energy'],dict(total=2,linked=1,counts=[1,1,1]))
            self.assertNotIn('url',json.dumps(data))
            q['sample_digest']='mismatch'
            self.assertEqual(summarize(root,record)['rows'],{})

    def test_missing_data_does_not_break_publish(self):
        dashboard = {'latest':None}
        attach(dashboard,None)
        self.assertEqual(dashboard['source_monitor']['status'],'unavailable')

