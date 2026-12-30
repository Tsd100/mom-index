"""Aggregate-only NAS diagnostics. No network access or changes to scores."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from mom_index.provenance import prepare_posts, verified_record
from mom_index.source_study import home, measure
from mom_index.window_study import BASE_DEFINITION, CUTOFF


def summarize(root, latest):
    root = Path(root)
    proof = latest['provenance']
    if not verified_record(latest) or proof['definition']['id'] != BASE_DEFINITION:
        return {'status': 'definition_changed'}
    records = json.loads((root/'production/history.json').read_text(encoding='utf8'))['records']
    later = {r['date'] for r in records if verified_record(r)
             and CUTOFF < r['date'] <= latest['date']
             and r['provenance']['definition']['id'] == BASE_DEFINITION}
    at = datetime.fromisoformat(proof['finished_at'])
    with closing(sqlite3.connect((root/'raw_posts.db').resolve().as_uri()+'?mode=ro', timeout=3, uri=True)) as db:
        groups = {}
        for key, raw in db.execute('SELECT sector, raw FROM raw_posts WHERE run_id=? ORDER BY id',
                                   (proof['run_id'],)):
            groups.setdefault(key, []).append(json.loads(raw))
    rows = {}
    for key, node in latest['sectors'].items():
        q = node['quality']
        posts = groups.get(key, [])
        cfg = proof['definition']['sectors'][key]
        if (not posts or q.get('collection_status') != 'ok' or q.get('failed_sources')
                or cfg['code'] != 'of'+cfg['etf']
                or prepare_posts(posts,at)[1]['sample_digest'] != q.get('sample_digest')):
            continue
        board = [p for p in posts if p.get('platform') == 'guba']
        own = [p for p in board if home(p,cfg['etf'])]
        if board:
            rows[key] = dict(total=len(board), linked=len(own), counts=measure(own,key,at))
    return dict(status='ok', date=latest['date'], cutoff=CUTOFF, days=len(later), rows=rows)


def attach(dashboard, root):
    try:
        dashboard['source_monitor'] = summarize(root, dashboard['latest'])
    except Exception as error:
        # An optional diagnostic must never prevent normal dashboard publication.
        print('来源统计暂不可用', type(error).__name__, flush=True)
        dashboard['source_monitor'] = {'status':'unavailable'}

