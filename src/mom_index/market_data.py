"""保存带标的与复权信息的完整日线；不把情绪快照间隔当作交易日。"""
import argparse
from datetime import timedelta
import json
import math
import time
from pathlib import Path
import requests

from mom_index.instruments import SECTORS
from mom_index.provenance import now_local, digest
from mom_index.file_io import atomic_json

DEFAULT_ROOT = Path(__file__).resolve().parents[1] / 'data'


def completed_rows(rows, now=None):
    now = now or now_local()
    cutoff = now.date().isoformat()
    complete_today = (now.hour, now.minute) >= (15, 15)
    result = {}
    for row in rows:
        date = row['date']
        __import__('datetime').date.fromisoformat(date)
        if date > cutoff or (date == cutoff and not complete_today):
            continue
        if any(not isinstance(row[k], (int, float)) or not math.isfinite(row[k]) or row[k] <= 0 for k in ('open', 'close')):
            raise ValueError('日线包含非正或无效价格')
        if date in result and result[date] != row:
            raise ValueError('同日行情冲突')
        result[date] = row
    return [result[date] for date in sorted(result)]


class MissingAdjusted(ValueError):
    """保留原响应供展示层校验，不把普通日线用作复权行情。"""

    def __init__(self, node):
        super().__init__('接口未返回前复权日线')
        self.node = node


def ordinary_display(code, node, benchmark_date, now=None):
    symbol = ('sh' if code.startswith(('5', '6')) else 'sz') + code
    if node['qt'][symbol][2] != code:
        raise ValueError('普通日线标的不符')
    rows = completed_rows([dict(date=r[0], open=float(r[1]), close=float(r[2]))
                           for r in node['day']], now)
    if not rows or rows[-1]['date'] != benchmark_date:
        raise ValueError('普通日线与基准日期不一致')
    return dict(source='tencent_day', adjustment='raw', etf=code, rows=rows,
                rows_hash=digest(rows), benchmark_date=benchmark_date)


def fetch_daily(code, days=180, now=None):
    symbol = ('sh' if code.startswith(('5', '6')) else 'sz') + code
    response = requests.get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',
                            params={'param': f'{symbol},day,,,{days},qfq'}, timeout=20)
    response.raise_for_status()
    node = response.json()['data'][symbol]
    # 不将未复权 day 静默标成 qfq。
    rows = node.get('qfqday')
    if not rows:
        raise MissingAdjusted(node)
    parsed = [{'date': r[0], 'open': float(r[1]), 'close': float(r[2])} for r in rows]
    return completed_rows(parsed, now)


def fetch_market(root=DEFAULT_ROOT, days=180):
    root = Path(root)
    codes = {cfg['etf'] for cfg in SECTORS.values()} | {'510300'}
    # 保留旧配置标的用于历史研究，不拿新ETF价格替换旧军工/能源价格。
    history = root / 'production' / 'history.json'
    if history.exists():
        for record in json.loads(history.read_text(encoding='utf-8')).get('records', []):
            for cfg in record.get('provenance', {}).get('definition', {}).get('sectors', {}).values():
                if str(cfg.get('etf', '')).isdigit():
                    codes.add(cfg['etf'])
                if str(cfg.get('code', '')).startswith('of'):
                    codes.add(cfg['code'][2:])
    dataset = {'schema_version': 1, 'source': 'tencent_fqkline', 'adjustment': 'qfq',
               'fetched_at': now_local().isoformat(), 'calendar_code': '510300',
               'calendar_basis': 'observed_benchmark_sessions_not_official_calendar',
               'instruments': {}, 'failures': {}}
    ordinary = {}
    for code in sorted(codes):
        try:
            try:
                rows = fetch_daily(code, days)
            except requests.Timeout:
                time.sleep(2)
                rows = fetch_daily(code, days)
            if not rows:
                raise ValueError('无已完成日线')
            dataset['instruments'][code] = {'rows': rows, 'rows_hash': digest(rows)}
            print(f'{code}: {len(rows)} 个已完成交易日 {rows[0]["date"]} ~ {rows[-1]["date"]}')
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            if isinstance(error, MissingAdjusted):
                ordinary[code] = error.node
            dataset['failures'][code] = {'type': type(error).__name__,
                                         'reason': str(error) if isinstance(error, ValueError) else '请求或响应结构异常'}
            print(f'{code}: 获取失败 {type(error).__name__}')
    if '510300' not in dataset['instruments']:
        raise RuntimeError('基准行情不可用，未覆盖现有数据集')
    # 单独存放展示补充行情，研究模块只消费 instruments。
    dataset['display_prices'] = {}
    for code in sorted({cfg['etf'] for cfg in SECTORS.values()} & dataset['failures'].keys()):
        try:
            dataset['display_prices'][code] = fetch_display_daily(code, days)
        except (requests.RequestException, ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
            dataset['failures'][code]['display_error'] = type(error).__name__
            if code in ordinary:
                try:
                    last = dataset['instruments']['510300']['rows'][-1]['date']
                    dataset['display_prices'][code] = ordinary_display(code, ordinary[code], last)
                except (ValueError, LookupError, TypeError, AttributeError) as exc:
                    dataset['failures'][code]['ordinary_error'] = type(exc).__name__
    root.mkdir(parents=True, exist_ok=True)
    snapshots = root / 'market_snapshots'
    snapshots.mkdir(exist_ok=True)
    dataset['dataset_id'] = digest(dataset)
    atomic_json(snapshots / (dataset['dataset_id'] + '.json'), dataset)
    atomic_json(root / 'market_history.json', dataset)
    return dataset


def fetch_display_daily(code, days=180, now=None):
    """独立前复权展示序列。按代码核对腾讯最新报价，不混接普通日线。"""
    now = now or now_local()
    if not (len(code) == 6 and code.isdigit() and code[0] in '156'):
        raise ValueError('无效 ETF 代码')
    market = int(code.startswith(('5', '6')))
    symbol = ('sh' if market else 'sz') + code
    tx = requests.get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',
                      params={'param':f'{symbol},day,,,10,qfq'}, timeout=12)
    tx.raise_for_status()
    ref = tx.json()['data'][symbol]
    prices = ref.get('qfqday') or ref['day']
    reference = completed_rows([dict(date=r[0], open=float(r[1]), close=float(r[2]))
                                for r in prices], now)
    response = requests.get('https://push2his.eastmoney.com/api/qt/stock/kline/get',
        params={'secid':f'{market}.{code}', 'fields1':'f1,f2,f3,f4,f5,f6',
                'fields2':'f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',
                'klt':'101','fqt':'1','beg':(now-timedelta(days=days*2)).strftime('%Y%m%d'),
                'end':now.strftime('%Y%m%d')}, timeout=15)
    response.raise_for_status()
    node = response.json()['data']
    if node['code'] != code or int(node['market']) != market:
        raise ValueError('备用行情标的或市场不符')
    parsed = [line.split(',') for line in node['klines']]
    rows = completed_rows([dict(date=r[0],open=float(r[1]),close=float(r[2])) for r in parsed], now)[-days:]
    if (not rows or not reference or rows[-1]['date'] != reference[-1]['date']
            or abs(rows[-1]['close']-reference[-1]['close']) > 0.00501):
        raise ValueError('备用行情与腾讯最新交易日或收盘价不符')
    return {'source':'eastmoney_fqt1','etf':code,'adjustment':'qfq','rows':rows,
            'rows_hash':digest(rows),'checked_close':reference[-1]['close']}


def add_display_prices(view, supplements, now):
    """只补整段缺失的展示行情，研究数据和正式评分均不变。"""
    status = view['market_status']
    coverage = status.setdefault('sectors', {})
    dates = set(view.get('price_real_dates', []))
    for key, cfg in view['instruments'].items():
        code = cfg['etf']
        prices = view['price_history'].setdefault(key, [])
        if prices or code not in supplements:
            continue
        node = supplements[code]
        kind = (node.get('source'), node.get('adjustment'))
        if (kind not in {('eastmoney_fqt1', 'qfq'), ('tencent_day', 'raw')}
                or node.get('etf') != code or node.get('rows_hash') != digest(node.get('rows'))):
            raise ValueError('展示行情校验失败')
        rows = completed_rows(node['rows'], now)
        if not rows:
            continue
        if kind[1] == 'raw' and rows[-1]['date'] != node.get('benchmark_date'):
            raise ValueError('普通日线批次日期不一致')
        prices.extend(dict(date=r['date'],price=r['close'],etf=code) for r in rows)
        dates.update(r['date'] for r in rows)
        coverage[key] = dict(status='ok',source=node['source'],adjustment=kind[1],count=len(rows),
                             latest=rows[-1]['date'],rows_hash=node['rows_hash'])
    view['price_real_dates'] = sorted(dates)
    count = sum(bool(view['price_history'][k]) for k in view['instruments'])
    status['status'] = 'ok' if count == len(view['instruments']) else 'partial' if count else 'unavailable'


if __name__ == '__main__':
    import os
    parser = argparse.ArgumentParser(description='获取带标的身份和时间证明的前复权日线')
    parser.add_argument('--days', type=int, default=180)
    parser.add_argument('--data-dir', type=Path, default=Path(os.environ.get('MOM_INDEX_DATA_DIR', DEFAULT_ROOT)))
    args = parser.parse_args()
    if not 10 <= args.days <= 1000:
        parser.error('--days 需在 10 到 1000 之间')
    fetch_market(args.data_dir, args.days)
