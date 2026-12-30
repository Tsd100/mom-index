"""Offline comparison of verified daily replays. Does not publish or modify inputs."""
import argparse
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path
from statistics import mean

from mom_index.instruments import record_instrument
from mom_index.market_data import completed_rows
from mom_index.provenance import SHANGHAI, digest, verified_record
from mom_index.replay import sha
from mom_index.research import evaluate
from mom_index.sample_insights import window_value, finite_number

WINDOWS = (24, 72, 168)


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def supplemental_bars(batch, benchmark):
    """Only whole, independently identified qfq series for sensitivity analysis."""
    if batch['dataset_id'] != digest({k:v for k,v in batch.items() if k != 'dataset_id'}):
        raise ValueError('行情批次校验失败')
    at = datetime.fromisoformat(batch['fetched_at'])
    if not at.tzinfo:
        raise ValueError('行情缺少时区')
    if (batch.get('calendar_code') != '510300' or batch.get('adjustment') != 'qfq'
            or batch.get('source') != 'tencent_fqkline' or not benchmark):
        raise ValueError('缺少核验基准')
    anchor = batch['instruments']['510300']
    if anchor['rows_hash'] != digest(anchor['rows']):
        raise ValueError('基准摘要错误')
    original = [r['date'] for r in completed_rows(anchor['rows'], at.astimezone(SHANGHAI))]
    out = {}
    for code, item in batch.get('display_prices', {}).items():
        if (item.get('source'), item.get('adjustment')) != ('eastmoney_fqt1', 'qfq'):
            continue
        if item['etf'] != code or item['rows_hash'] != digest(item['rows']):
            raise ValueError('标的或摘要不一致')
        rows = completed_rows(item['rows'], at.astimezone(SHANGHAI))
        if not rows or rows != item['rows']:
            continue
        if not original or rows[-1]['date'] != original[-1] or rows[-1]['date'] > benchmark[-1]:
            continue
        if [r['date'] for r in rows] != [d for d in original if d >= rows[0]['date']]:
            continue
        rows = [r for r in rows if r['date'] >= benchmark[0]]
        if not rows:
            continue
        dates = [d for d in benchmark if rows[0]['date'] <= d <= rows[-1]['date']]
        if ([r['date'] for r in rows] != dates or not finite_number(item.get('checked_close'))
                or abs(rows[-1]['close'] - item['checked_close']) > 0.00501):
            continue
        out[code] = {r['date']:r for r in rows}
    return out


def select_daily(records, published):
    final = {(r['date'], r['provenance']['run_id']):r for r in published if verified_record(r)}
    selected = {}
    for r in records:
        key = r['date'], r['provenance']['run_id']
        if (r['source'] != 'reconstructed' or not r['audit']['original_run_verified']
                or key not in final):
            continue
        original = r['audit']['original_provenance']
        if original['definition']['id'] != final[key]['provenance']['definition']['id']:
            raise ValueError('生产口径不匹配')
        if r['date'] in selected:
            raise ValueError('同日有多个最终快照')
        selected[r['date']] = r
    latest = max(published, key=lambda r:r['date'])['provenance']['definition']
    return [r for d,r in sorted(selected.items())
            if r['audit']['original_provenance']['definition']['id'] == latest['id']]


def last_before_open(records, dates):
    by_open = {}
    for record in sorted(records, key=lambda r:r['date']):
        entry = next((d for d in dates if d > record['date']), None)
        if entry and record['date'] >= dates[0]:
            by_open[entry] = record
    return list(by_open.values())


def compare(records, market, extra, horizon):
    calendar = [r['date'] for r in market['instruments']['510300']['rows']]
    selected = last_before_open(records, calendar)
    # Compute original research path first. Never add display bars to the primary batch.
    strict = {}
    for h in (None, *WINDOWS):
        result = evaluate(selected, market, (horizon,), allow_reconstructed=True, window_hours=h)
        strict[h] = {(s['entry_date'],s['sector']):s['etf_return'] for s in result['samples']}
    expanded = {h:dict(v) for h,v in strict.items()}
    scores = {}
    for r in selected:
        stamp = datetime.fromisoformat(r['provenance']['finished_at'])
        if not stamp.tzinfo or stamp.astimezone(SHANGHAI).date().isoformat() != r['date']:
            continue
        future = [d for d in calendar if d > r['date']][:horizon]
        if len(future) != horizon:
            continue
        for sector, node in r['sectors'].items():
            cfg = record_instrument(r, sector)
            if not cfg or not node.get('definition_id'):
                continue
            code = cfg['etf']
            key = future[0],sector
            for h in WINDOWS:
                score = window_value(node,h)
                if score is None:
                    continue
                scores[h,key] = score
                bars = extra.get(code, {})
                if code not in market['instruments'] and all(d in bars for d in future):
                    expanded[h][key] = bars[future[-1]]['close']/bars[future[0]]['open']-1

    def paired(table, windows):
        common = set.intersection(*(set(table[h]) for h in windows))
        by_date = defaultdict(list)
        for key in sorted(common):
            by_date[key[0]].append(key)
        # Equal-weight by day, excluding overlapping holding intervals.
        end = ''
        days = []
        for day in sorted(by_date):
            if day > end:
                days.append(day)
                end = calendar[calendar.index(day)+horizon-1]
        def avg(fn):
            return round(100*mean(mean(fn(k) for k in by_date[d]) for d in days),4) if days else None
        return dict(pairs=len(common), sessions=len(days), retained=sum(len(by_date[d]) for d in days),
                    hold_pct=avg(lambda k:table[windows[0]][k]),
                    exposure_pct={h:avg(lambda k:int(scores[h,k]<20)) for h in windows},
                    strategy_pct={h:avg(lambda k:table[h][k] if scores[h,k]<20 else 0) for h in windows})
    return {name:dict(n={str(h or 'formal'):len(v) for h,v in t.items()},
                      matched=paired(t, WINDOWS), medium_long=paired(t,(72,168)))
            for name,t in [('strict',strict),('sensitivity',expanded)]}


# Frozen after the initial study. Do not select dates or change rules based on later returns.
CUTOFF = '2026-12-29'
BASE_DEFINITION = '371dc4a1dcd971bcdc2e4952f40a21f8237298c2df172540184dbff19610de58'
BASE_RULE = '003007a2eb60bbd5157be4def73186932771f4247b9bfccf8c92b224ec7909d9'


def holdout(records, published, rule_id):
    if rule_id != BASE_RULE:
        raise ValueError('重算规则已变化，不能混入样本外验证')
    later = [r for r in published if r['date'] > CUTOFF and verified_record(r)]
    if any(r['provenance']['definition']['id'] != BASE_DEFINITION for r in later):
        raise ValueError('新采样口径需另建验证组')
    selected = select_daily(records, later) if later else []
    if later and len(selected) != len(later):
        raise ValueError('样本外日期与可追溯重算结果不完整，请核对运行记录')
    return selected


def study(root, replay, out_of_sample=False):
    manifest = read(replay/'manifest.json')
    if sha(replay/'history.json') != manifest['history_sha256'] or sha(root/'raw_posts.db') != manifest['source_db_sha256']:
        raise ValueError('重算输入或结果摘要不符')
    source = read(replay/'history.json')['records']
    final = read(root/'production/history.json')['records']
    if out_of_sample:
        records = holdout(source, final, manifest['rule_id'])
        if not records:
            return dict(cutoff=CUTOFF, days=0, status='awaiting_new_snapshots')
    else:
        records = select_daily(source, final)
    if not records:
        raise ValueError('没有同口径可核验的最终快照')
    market = read(root/'market_history.json')
    calendar = [r['date'] for r in market['instruments']['510300']['rows']]
    evaluate([],market,(1,))
    extra = supplemental_bars(market, calendar)
    for file in sorted(root.glob('prior-*.json')):
        for code, bars in supplemental_bars(read(file),calendar).items():
            if code not in extra or max(bars)>max(extra[code]):
                extra[code]=bars
    universe = records[-1]['audit']['original_provenance']['definition']['sectors']
    counts = Counter()
    for r in records:
        for node in r['sectors'].values():
            counts['formal'] += int(node.get('index') is not None and node['quality']['status']=='ok')
            for h in WINDOWS:
                counts[h] += int(window_value(node,h) is not None)
    changes = defaultdict(list)
    for prev, cur in zip(records, records[1:]):
        if (date.fromisoformat(cur['date'])-date.fromisoformat(prev['date'])).days != 1:
            continue
        for key, node in cur['sectors'].items():
            prior = prev['sectors'].get(key, {})
            if not node.get('definition_id') or node['definition_id'] != prior.get('definition_id'):
                continue
            for h in WINDOWS:
                a, b = window_value(prior,h), window_value(node,h)
                if a is not None and b is not None:
                    changes[h].append(abs(a-b))
    stability = {h:dict(pairs=len(v), mean_abs_change=mean(v)) for h,v in changes.items()}
    return dict(scope='out_of_sample' if out_of_sample else 'all', stability=stability, version=manifest['version'], batch=market['dataset_id'], first=records[0]['date'],
                last=records[-1]['date'], days=len(records), possible=len(records)*len(universe),
                coverage=dict(counts), supplements={k:max(v) for k,v in extra.items()},
                horizons={n:compare(records,market,extra,n) for n in (1,5,10,20)})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path)
    parser.add_argument('replay', type=Path)
    parser.add_argument('--out-of-sample', action='store_true',
                        help='限 2026-12-29 之后同口径的已核验快照')
    args = parser.parse_args()
    print(json.dumps(study(args.root,args.replay,args.out_of_sample),ensure_ascii=False,indent=2))
