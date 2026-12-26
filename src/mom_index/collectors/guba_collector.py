"""
东方财富股吧采集器 — 反检测升级版
支持板块: 纳斯达克ETF, 黄金ETF, 通信ETF(CPO), 半导体ETF
"""
import re
import html as html_mod
import os
import requests
import time
from datetime import datetime
from typing import List, Dict, Optional

from .anti_detection import get_anti_detection

from mom_index.instruments import SECTORS

PROXY = None

_ad = get_anti_detection()

# 每个板块抓取页数（可环境变量覆盖）
MAX_PAGES = int(os.environ.get("GUBA_PAGES", "3"))


class IdentityChallengeError(RuntimeError):
    """响应为身份核验页，不是可分析的股吧列表。"""


def fetch_board(code: str, page: int = 1) -> str:
    """获取股吧页面HTML — 使用反检测请求头"""
    if page <= 1:
        url = f"https://guba.eastmoney.com/list,{code}.html"
    else:
        url = f"https://guba.eastmoney.com/list,{code},f_{page}.html"
    headers = _ad.get_common_headers(referer="https://guba.eastmoney.com")
    resp = requests.get(url, headers=headers, proxies=PROXY, timeout=15)
    resp.raise_for_status()
    resp.encoding = 'utf-8'
    if re.search(r'<title>\s*身份核实\s*</title>', resp.text):
        raise IdentityChallengeError('数据源要求身份核实，暂停该来源采集')
    return resp.text


def parse_posts(html_content: str) -> List[Dict]:
    """按单条 articleh 行解析字段，支持 span/cite，避免跳过标题后字段错位。"""
    rows = re.findall(r'<div\b[^>]*class=[\"\'][^\"\']*\barticleh\b[^\"\']*[\"\'][^>]*>(.*?)</div>', html_content, re.S)
    posts = []
    for row in rows:
        match = re.search(r'<a[^>]*href="(/news,[^"]*)"[^>]*title="([^"]*)"[^>]*>', row, re.S)
        if not match:
            continue
        url, title = match.groups()
        title = html_mod.unescape(title.strip())
        if not title or title == '点击开始搜索':
            continue

        def field(name, fallback):
            value = re.search(r'<(?:span|cite)\b[^>]*class="[^\"]*\b' + name + r'\b[^\"]*"[^>]*>(.*?)</(?:span|cite)>', row, re.S)
            return html_mod.unescape(re.sub(r'<[^>]+>', '', value.group(1))).strip() if value else fallback

        updated = field('l5', '未知')
        posts.append({
            'id': f"guba_{url.split(',')[-1].replace('.html', '')}",
            'title': title, 'url': f'https://guba.eastmoney.com{url}',
            'platform': 'guba', 'source': 'real', 'author': field('l4', '未知'),
            'reads': field('l1', '0'), 'replies': field('l2', '0'),
            'date': updated, 'list_updated_at': updated,
            'collected_at': datetime.now().astimezone().isoformat(),
        })
    return posts


def beyond_windows(posts, now):
    """仅在整页可确认已超出最长观察窗口时结束。"""
    from mom_index.provenance import MIN_POSTS, parse_list_time
    times = [parse_list_time(p.get('list_updated_at'), now) for p in posts]
    return len(times) >= MIN_POSTS and all(
        stamp and (now - stamp).total_seconds() > 168 * 3600 for stamp in times)


def collect_all(pages: int = None, report: Dict = None) -> Dict[str, List[Dict]]:
    """采集所有板块 — 翻多页 + 按帖子ID去重，带人类延迟防触发风控

    低活跃板块首页帖子几天不变，翻页后样本更充分、指数更有区分度。
    某页没有新帖时提前结束，避免无谓请求。
    """
    pages = pages or MAX_PAGES
    result = {}
    paused = False
    for sector_key, cfg in SECTORS.items():
        state = {'status': 'ok', 'requested_pages': pages, 'fetched_pages': 0,
                 'parsed_count': 0, 'duplicate_count': 0}
        if paused:
            result[sector_key] = []
            if report is not None:
                report[sector_key] = dict(state, status='failed', error_type='IdentityChallengeError')
            continue
        seen = set()
        posts = []
        try:
            for page in range(1, pages + 1):
                try:
                    html = fetch_board(cfg["code"], page)
                except (requests.Timeout, requests.ConnectionError) as exc:
                    # 只重试当前页一次。证书、代理、身份核验和业务错误不重试。
                    if isinstance(exc, (requests.exceptions.SSLError, requests.exceptions.ProxyError)):
                        raise
                    state.setdefault('retried_pages', []).append(page)
                    time.sleep(2)
                    html = fetch_board(cfg["code"], page)
                parsed = parse_posts(html)
                state['fetched_pages'] += 1
                state['parsed_count'] += len(parsed)
                if not parsed:
                    state['status'] = 'empty' if not posts else 'partial'
                new_count = 0
                for p in parsed:
                    key = p.get("id") or p.get("url") or p.get("title")
                    if key not in seen:
                        seen.add(key)
                        posts.append(p)
                        new_count += 1
                    else:
                        state['duplicate_count'] += 1
                print(f"  [{cfg['name']}] 第{page}页 解析{len(parsed)}条 新增{new_count}条")
                if new_count == 0:
                    break
                if page < pages and os.getenv('GUBA_ADAPTIVE') == '1':
                    from mom_index.provenance import now_local
                    if beyond_windows(parsed, now_local()):
                        state['stop_reason'] = 'outside_168h'
                        break
                # 翻页之间加延迟
                _ad.sleep_like_human("scroll")
            result[sector_key] = posts
            print(f"  [{cfg['name']}] 合计 {len(posts)} 条（去重后）")
        except Exception as e:
            print(f"  [{cfg['name']}] 采集失败: {e}")
            result[sector_key] = posts
            state['status'] = 'partial' if posts else 'failed'
            state['error_type'] = type(e).__name__
            paused = isinstance(e, IdentityChallengeError)
        if report is not None:
            report[sector_key] = state
        # 板块之间加延迟
        _ad.sleep_like_human("scroll")
    return result


if __name__ == "__main__":
    data = collect_all()
    for k, v in data.items():
        print(f"{k}: {len(v)} posts")
