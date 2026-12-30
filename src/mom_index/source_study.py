"""One-off source comparison. Never writes posts, changes instruments or publishes signals."""
import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import requests

from mom_index.analyzer.llm_analyzer import analyze_post
from mom_index.collectors.guba_collector import IdentityChallengeError, fetch_board, parse_posts
from mom_index.provenance import now_local, prepare_posts
from mom_index.sample_insights import window_scores

# Separate ETF and feeder populations, even when they follow the same index.
GROUPS = {
    'new_energy': ('516160', '516090', '516850', '159875'),
    'petrochemical': ('159731',),
    'feeder': ('017855', '017856'),
}


def board(code):
    return ('of' if code.startswith('0') else 'sh' if code.startswith('5') else 'sz') + code


def measure(posts, sector, at):
    accepted, quality = prepare_posts(posts, at)
    quality['collection_status'] = 'ok'
    results = [analyze_post(post, sector) for post in accepted]
    scores = window_scores(accepted, results, quality, at)
    return [scores[str(h)]['count'] for h in (24, 72, 168)]


def home(post, code):
    path = urlsplit(post.get('url', '')).path
    return path.startswith('/news,' + board(code) + ',')


def exchange_discussion(html, code):
    """Cross-check only. Full-year timestamps, matching board and ordinary posts only."""
    match = re.search(r'var\s+article_list\s*=\s*', html)
    if not match:
        raise ValueError('无法识别交易所代码页')
    rows = json.JSONDecoder().raw_decode(html[match.end():])[0]['re']
    if not rows or not any(r['stockbar_code'] == board(code) for r in rows):
        raise ValueError('无同标的记录')
    return [dict(id='guba_'+str(r['post_id']), platform='guba',
                 title=r['post_title'], list_updated_at=r['post_last_time'])
            for r in rows if r['stockbar_code'] == board(code) and r['post_type'] == 0]


def collect(code, fetch=fetch_board):
    posts = []
    for page in range(1, 4):
        html = fetch('of'+code, page)
        items = parse_posts(html)
        if not items or (page == 1 and not any(home(x, code) for x in items)):
            raise ValueError('缺页或标的无法确认')
        posts.extend(items)
        time.sleep(1)
    return posts


def survey():
    samples, ordinary, errors = {}, {}, {}
    for group, codes in GROUPS.items():
        for code in codes:
            try:
                samples[code] = collect(code)
                if group != 'feeder':
                    ordinary[code] = exchange_discussion(fetch_board(board(code)), code)
            except IdentityChallengeError:
                return dict(status='paused_identity_challenge', blocked=code, counts={})
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                errors[code] = type(exc).__name__
            time.sleep(1)
    at = now_local()
    output = {}
    for group, codes in GROUPS.items():
        sector = 'petrochemical' if group == 'feeder' else group
        pool = []
        for code in codes:
            if code not in samples:
                continue
            rows = samples[code]
            own = [x for x in rows if home(x,code)]
            pool.extend(own)
            output[code] = dict(current=measure(rows,sector,at), own=measure(own,sector,at),
                                ordinary_first_page=measure(ordinary[code],sector,at)
                                if code in ordinary else None)
        if len(codes)>1 and all(c in samples for c in codes):
            output[group+'_deduplicated'] = measure(pool,sector,at)
    return dict(at=at.isoformat(), hours=[24,72,168], counts=output, errors=errors)


def archive(root, replay):
    """Compare the same final snapshots, with and without off-board references."""
    from mom_index.replay import sha
    from mom_index.window_study import read, select_daily
    manifest = read(replay/'manifest.json')
    db = root/'raw_posts.db'
    if sha(db) != manifest['source_db_sha256'] or sha(replay/'history.json') != manifest['history_sha256']:
        raise ValueError('重算与来源不一致')
    records = select_daily(read(replay/'history.json')['records'],
                           read(root/'production/history.json')['records'])
    conn = sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)
    result = {}
    try:
        for sector in ('new_energy', 'petrochemical'):
            code = GROUPS[sector][0]
            days = []
            for record in records:
                node = record['sectors'].get(sector)
                if not node or node['quality'].get('collection_status') != 'ok' or node['quality'].get('failed_sources'):
                    continue
                if node['instrument']['code'] != 'of'+code:
                    raise ValueError('历史标的不一致')
                proof = record['provenance']
                rows = [json.loads(r[0]) for r in conn.execute(
                    'SELECT raw FROM raw_posts WHERE sector=? AND run_id=? ORDER BY id',
                    (sector,proof['run_id']))]
                at = datetime.fromisoformat(proof['finished_at'])
                current = measure(rows, sector, at)
                if current != [node['window_scores'][str(h)]['count'] for h in (24,72,168)]:
                    raise ValueError('无法复现分窗样本量')
                own = [x for x in rows if home(x,code)]
                days.append(dict(date=record['date'], current=current, own=measure(own,sector,at),
                                 total=len(rows), attributed=len(own)))
            result[sector] = days
    finally:
        conn.close()
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--live', action='store_true', help='仅获取候选股吧的公开页面')
    mode.add_argument('--archive', type=Path, nargs=2, metavar=('ROOT','REPLAY'))
    args = parser.parse_args()
    print(json.dumps(survey() if args.live else archive(*args.archive),ensure_ascii=False,indent=2))

