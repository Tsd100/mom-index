// 使用已有 Chromium 与原生 CDP，无额外 npm 依赖。截图只放 output/。
import {spawn} from 'node:child_process';
import {readFile, writeFile, mkdir, mkdtemp} from 'node:fs/promises';
import {createServer} from 'node:http';
import {resolve, join} from 'node:path';
import assert from 'node:assert/strict';

const browser = process.argv[2] || process.env.CHROME_PATH;
assert(browser, '提供已有 Chromium 可执行文件路径');
const out = resolve('output');
await mkdir(out, {recursive: true});
const profile = await mkdtemp(join(out, 'qa-browser-'));
const html = await readFile('src/mom_index/frontend/dashboard.html', 'utf8');
const chartjs = await readFile('src/mom_index/frontend/vendor/chart.umd.min.js');
const trendModel = await readFile('src/mom_index/frontend/trend-model.js');
const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map(m => m[1]);
await writeFile(join(out, 'dashboard-check.js'), scripts.join('\n'));
const ids = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]));
for (const script of scripts) {
  for (const match of script.matchAll(/getElementById\(['"]([^'"]+)['"]\)/g)) {
    assert(ids.has(match[1]), `缺少 ID ${match[1]}`);
  }
}
const fixture = {
  schema_version: 2, mode: 'production', real_record_count: 3, record_count: 3,
  excluded_records: {mock: 29, unverified: 3}, real_dates: ['2026-10-13', '2026-10-14', '2026-10-15'],
  price_real_dates: ['2026-10-13', '2026-10-14', '2026-10-15'],
  latest: {date: '2026-10-15', provenance: {schema_version: 2, run_id: 'browser-test', mock_excluded: true,
    started_at: new Date(Date.now() - 12000).toISOString(), finished_at: new Date().toISOString(),
    definition: {id: 'browser-test-definition', audit_id: 'browser-audit-fingerprint'},
    sources: {guba: {status: 'partial', sectors: {gold: {status: 'partial', parsed_count: 30,
      requested_pages: 3, fetched_pages: 2, error_type: 'Timeout'}}}, xhs: {status: 'disabled'}, xueqiu: {status: 'disabled'}}},
    sectors: {gold: {index: 45, interpretation: '开始升温', quality: {status: 'ok', sample_count: 50,
      valid_count: 45, fresh_count: 40, newly_seen_count: 20, previously_seen_count: 30},
      details: {}, top_newbie_posts: [{title: '<img src=x onerror="window.injected=true">', source_url: 'https://guba.eastmoney.com/news,sh518880,1.html', score: 50,
        reasoning: '测试转义', key_signals: ['小白'], intent_label: '买入'}]}}},
  signals: [{sector: 'gold', name: '黄金', index: 45, delta: 1, level: 'watch', action: '开始升温', extras: ''}],
  sector_history: {gold: [{date: '2026-10-15', index: 45}]},
  price_history: {gold: [{date: '2026-10-13', price: 8}, {date: '2026-10-14', price: 9}, {date: '2026-10-15', price: 8.5}]},
  daily_summary: {status:'ready',date:'2026-10-15',available_count:1,total_count:1,
    highlights:[{sector:'gold',index:45,delta:15,comparison_date:'2026-10-12',valid_count:45,sample_count:50,
      evidence:[{title:'<img src=x onerror="window.injected=true">',reasoning:'命中加仓',
        source_url:'https://guba.eastmoney.com/news,sh518880,1.html'}]}],unavailable:[],not_comparable:[]},
};
fixture.latest.sectors.gold.recent_observation = {version:'recent-updated-v1',status:'ok',recent_count:35,valid_count:45,
  unknown_time_count:0,directions:{buy:20,sell:5,neutral:10},mean_sentiment:0.25};
fixture.quality_overview = {expired:false,current_qualified_count:1,total_count:1,observed_dates:3,
  sectors:{gold:{status:'ok',collection_status:'ok',valid_count:45,recent_count:35,
    last_collection_success_at:'2026-10-15T17:00:00+08:00',last_qualified_at:'2026-10-15T17:00:00+08:00',
    consecutive_failed_observations:0,reasons:[]}}};
fixture.daily_summary.highlights[0].component_change = {status:'ok',items:[
  {key:'feature_share',label:'特征帖占比',change:5}, {key:'feature_strength',label:'平均特征分',change:5},
  {key:'emotion_extremity',label:'情绪极端度',change:5},{key:'feature_purity',label:'高分特征帖占比',change:0}],rounding_residual:0};
Object.assign(fixture.sector_history.gold[0],{definition_id:'test',quality:{status:'ok',valid_count:45},
  details:{mom_buy_index:20,mom_sell_index:10},top_newbie_posts:fixture.latest.sectors.gold.top_newbie_posts,
  observed_at:fixture.latest.provenance.finished_at,instrument:{etf:'518880'}});
fixture.instruments={gold:{etf:'518880'},chip:{etf:'159995'}};
fixture.sector_history.chip=[{...fixture.sector_history.gold[0],index:55}];
fixture.sector_history.gold[0].recent_observation = {
  version:'recent-updated-v1',time_basis:'list_updated_at_not_publication',window_hours:24,
  status:'ok',valid_count:228,recent_count:108,directions:{buy:54,sell:27,neutral:27}
};
const server = createServer((req, res) => {
  if (req.url === '/trend-model.js') {
    res.setHeader('Content-Type','application/javascript');res.end(trendModel);
  } else if (req.url === '/vendor/chart.umd.min.js') {
    res.setHeader('Content-Type', 'application/javascript'); res.end(chartjs);
  } else if (req.url === '/data/service_status.json') {
    res.setHeader('Content-Type', 'application/json');
    res.end(JSON.stringify({collection_time:'17:00',status:'partial',next_run_at:'2026-10-25T17:00:00+08:00',result:{valid_sectors:1,total_sectors:12}}));
  } else if (req.url?.startsWith('/data/')) {
    if (dashboardFailure) {res.statusCode = 503; res.end('offline'); return;}
    res.setHeader('Content-Type', 'application/json'); res.end(JSON.stringify(fixture));
  } else {res.setHeader('Content-Type', 'text/html; charset=utf-8'); res.end(html);}
});
let dashboardFailure = false;
await new Promise(r => server.listen(0, '127.0.0.1', r));
const chrome = spawn(browser, ['--headless=new', '--no-first-run', '--no-default-browser-check',
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], {stdio: 'ignore', windowsHide: true});
let ws;
try {
  let port;
  for (let i = 0; i < 100; i++) {
    try {port = (await readFile(join(profile, 'DevToolsActivePort'), 'utf8')).split('\n')[0]; break;} catch {}
    await new Promise(r => setTimeout(r, 100));
  }
  assert(port, 'Chromium 未启动');
  let tab;
  for (let attempt=0;attempt<50;attempt++) {
    const tabs=await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
    tab=tabs.find(t=>t.type==='page');
    if(tab) break;
    await new Promise(resolve=>setTimeout(resolve,100));
  }
  assert(tab,'Chromium 未创建预览页');
  ws = new WebSocket(tab.webSocketDebuggerUrl);
  await new Promise((r, reject) => {ws.onopen = r; ws.onerror = reject;});
  let sequence = 0;
  const pending = new Map(), errors = [];
  ws.onmessage = event => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const p = pending.get(message.id);
      if (p) {clearTimeout(p.timer); pending.delete(message.id); message.error ? p.reject(message.error) : p.resolve(message.result);}
    } else if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails.text);
  };
  const call = (method, params = {}) => new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => reject(new Error(`CDP timeout: ${method}`)), 15000);
    pending.set(id, {resolve, reject, timer}); ws.send(JSON.stringify({id, method, params}));
  });
  const evaluate = async expression => {
    const result = await call('Runtime.evaluate', {expression, returnByValue: true, awaitPromise: true});
    assert(!result.exceptionDetails, JSON.stringify(result.exceptionDetails));
    return result.result.value;
  };
  await call('Runtime.enable');
  await call('Page.enable');
  for (const dpr of [1, 2]) {
    await call('Emulation.setDeviceMetricsOverride', {width: 1280, height: 960, deviceScaleFactor: dpr, mobile: false});
    await call('Page.navigate', {url: `http://127.0.0.1:${server.address().port}/`});
    let ready = false;
    for (let i = 0; i < 100; i++) {
      ready = await evaluate(`typeof Chart !== 'undefined' && typeof trendData !== 'undefined' && trendData !== null`);
      if (ready) break;
      await new Promise(r => setTimeout(r, 100));
    }
    assert(ready, 'Chart.js 或历史快照未加载');
    assert.equal(await evaluate("document.querySelectorAll('.window-grid button').length"),4);
    await evaluate(`document.querySelector('.window-grid button[data-metric="window72"]').click()`);
    assert.deepEqual(await evaluate('[trendView.metric,trendView.start,trendView.end]'),
      ['window72','2026-10-09','2026-10-15']);
    await evaluate("document.getElementById('trend-metric').value='snapshot'");
    assert.equal(await evaluate("document.querySelectorAll('#replay-day option').length"),3,'快照日期未载入');
    assert.equal(await evaluate("document.querySelectorAll('.matrix tbody tr').length"),2,'热力图缺少板块');
    await evaluate(`document.getElementById('trend-range').value='custom';document.getElementById('trend-start').value='2026-10-13';document.getElementById('trend-end').value='2026-10-15';document.getElementById('trend-price').checked=true;renderCharts(trendData)`);
    assert.equal(await evaluate(`document.querySelectorAll('canvas').length`),2,'固定测试区间应生成两张图');
    assert(await evaluate(`document.getElementById('quality-overview')?.textContent.includes('最近抓取成功')`), '缺少质量面板');
    assert(await evaluate(`document.getElementById('recent-observations')?.textContent.includes('35/45') && document.getElementById('recent-observations')?.textContent.includes('买入表达 20')`), '近期观察数量或方向缺失');
    assert(await evaluate(`document.querySelector('.component-change')?.textContent.includes('特征帖占比')`), '公式变化拆解未显示');
    const precisionText = await evaluate(`renderComponentChange({status:'ok',items:[{label:'分量',change:-1.3333}],rounding_residual:-0.0503})`);
    assert(precisionText.includes('-1.3333') && precisionText.includes('-0.0503'), '展示舍入丢失核对精度');
    assert(await evaluate(`document.getElementById('daily-summary')?.textContent.includes('2026-10-12') && document.getElementById('daily-summary')?.textContent.includes('+15.0')`), '每日摘要未显示实际比较日期与变化');
    assert(await evaluate(`document.querySelector('#daily-summary .summary-source')?.getAttribute('href') === 'https://guba.eastmoney.com/news,sh518880,1.html'`), '摘要原帖链接丢失');
    await evaluate(`document.querySelector('#daily-summary details').open = true`);
    assert(await evaluate(`document.getElementById('runtime-status').textContent.includes('17:00') && document.getElementById('runtime-status').textContent.includes('1/12')`), 'NAS每日采集状态未显示');
    await new Promise(r => setTimeout(r, 1200));
    const chartData = await evaluate(`(() => {const chart=Object.values(Chart.instances)[0];return {labels:chart?.data.labels,series:chart?.data.datasets.map(d=>d.data)}})()`);
    assert.deepEqual(chartData.labels, ['2026-10-13', '2026-10-14', '2026-10-15'], '应保留完整日期和缺采集日');
    assert.deepEqual(chartData.series[0], [null, null, 45], '缺少情绪记录的价格日应保持空值');
    assert.deepEqual(chartData.series[1], [8, 9, 8.5]);
    assert.equal(await evaluate(`Chart.getChart('chart-gold').scales.y.max`),60,'评分纵轴应按区间内所有板块的最高分扩展');
    await evaluate(`document.getElementById('trend-day').value='2026-10-14';document.getElementById('trend-day').dispatchEvent(new Event('change'))`);
    assert(await evaluate(`document.getElementById('trend-detail').textContent.includes('没有已核验')`),'缺日被伪装成历史快照');
    await evaluate(`document.getElementById('trend-sector').value='chip';document.getElementById('trend-sector').dispatchEvent(new Event('change'))`);
    assert.equal(await evaluate(`Object.values(Chart.instances)[0].data.datasets[0].data.at(-1)`),55,'板块切换失败');
    assert.equal(await evaluate(`Chart.getChart('chart-chip').scales.y.max`),60,'切换板块不应改变评分纵轴');
    await evaluate(`document.getElementById('trend-sector').value='gold';document.getElementById('trend-metric').value='buy';renderCharts(trendData)`);
    assert.equal(await evaluate(`Object.values(Chart.instances)[0].data.datasets[0].data.at(-1)`),20,'指标切换失败');
    await evaluate(`document.getElementById('trend-metric').value='recentBuy';renderCharts(trendData)`);
    assert.equal(await evaluate(`Object.values(Chart.instances)[0].data.datasets[0].data.at(-1)`),50,'近期方向占比未接入图表');
    assert.equal(await evaluate(`Chart.getChart('chart-gold').scales.y.max`),100,'百分比图维持 0–100%');
    await evaluate(`document.getElementById('trend-metric').value='recentCount';renderCharts(trendData)`);
    assert(await evaluate(`Object.values(Chart.instances)[0].scales.y.max>=108`),'近期样本数被100上限截断');
    await evaluate(`document.getElementById('trend-metric').value='index';renderCharts(trendData)`);
    await new Promise(r=>setTimeout(r,700));
    const clickPoint=await evaluate(`(()=>{const c=Object.values(Chart.instances)[0];c.canvas.scrollIntoView({block:'center'});const r=c.canvas.getBoundingClientRect(),p=c.getDatasetMeta(0).data[2];return {x:r.left+p.x,y:r.top+p.y};})()`);
    await call('Input.dispatchMouseEvent',{type:'mousePressed',...clickPoint,button:'left',clickCount:1});
    await call('Input.dispatchMouseEvent',{type:'mouseReleased',...clickPoint,button:'left',clickCount:1});
    await new Promise(r=>setTimeout(r,150));
    assert.equal(await evaluate(`document.getElementById('trend-day').value`),'2026-10-15','点选趋势图未联动日期');
    assert(await evaluate(`document.getElementById('trend-detail').textContent.includes('518880')`),'历史标的详情未显示');
    const windows = await evaluate(`(() => {
      const windowInputBackup = trendData;
      const input = structuredClone(trendData);
      const base = input.sector_history.gold[0];
      input.sector_history.gold = [30, 29, 37].map((count,i)=>({
        ...base,date:'2026-10-'+(13+i),quality:{status:'stale',collection_status:'ok'},
        window_scores:{72:{version:'snapshot-window-v1',count,status:count<30?'insufficient':'ok',score:count<30?null:42}}
      }));
      document.getElementById('trend-metric').value='window72';
      renderCharts(input);
      const values = Chart.getChart('chart-gold').data.datasets[0].data.slice();
      document.getElementById('trend-metric').value='index';
      renderCharts(windowInputBackup);
      return values;
    })()`);
    assert.deepEqual(windows,[42,null,42],'72 小时评分应在样本不足时断线');
    const observationChart = await evaluate(`(() => {
      const data = structuredClone(trendData);
      const strong = data.sector_history.gold[0];
      const stale = {...strong,date:'2026-10-14',index:null,
        quality:{status:'stale',collection_status:'ok',valid_count:216,valid_fresh_count:46},
        score_components:{version:'weighted-features-v1',
          values:{feature_share:5,feature_strength:8,emotion_extremity:2,feature_purity:2}}};
      const failed = {...stale,date:'2026-10-13',quality:{status:'collection_failed'}};
      data.sector_history.gold = [failed,stale,strong];
      document.getElementById('trend-metric').value='snapshot';
      renderCharts(data);
      renderTrendDetail(stale.date);
      const chart=Chart.getChart('chart-gold');
      return {data:chart.data.datasets[0].data,segments:chart.getDatasetMeta(0).dataset.segments,
        detail:document.getElementById('trend-detail').textContent,
        summary:document.getElementById('trend-summary').textContent};
    })()`);
    assert.deepEqual(observationChart.data,[null,17,45],'缺口、偏旧评分和正式值应各自正确显示');
    assert.deepEqual(observationChart.segments.map(s=>[s.start,s.end,s.style.borderDash]),[[1,2,[6,4]]],
      '偏旧点应实际绘出虚线，且不可跨采集失败日期');
    assert.match(observationChart.detail,/样本观察评分 17 分.*样本偏旧/);
    assert.match(observationChart.summary,/可观察 2 天，其中样本偏旧 1 天/);
    await evaluate(`document.getElementById('trend-metric').value='index';renderCharts(trendData)`);
    const segmentColors = await evaluate(`(() => {
      const a={index:30,definition_id:'v1'}, b={index:60,definition_id:'v1'}, failed={index:null,definition_id:'v1'}, changed={index:45,definition_id:'v2'};
      return [emotionSegmentColor([a,null,b],0,2,'#abc'), emotionSegmentColor([a,failed,b],0,2,'#abc'), emotionSegmentColor([a,null,changed],0,2,'#abc')];
    })()`);
    assert.deepEqual(segmentColors, ['#abc', 'transparent', 'transparent'], '曲线应只跨过纯价格日期');
    assert.equal(await evaluate(`emotionSegmentColor([{index:30},{index:40}],0,1,'#abc')`),'transparent','未知口径不应连线');
    const pixels = await evaluate(`Array.from(document.querySelectorAll('canvas')).map(canvas => {
      const rgba=canvas.getContext('2d').getImageData(0,0,canvas.width,canvas.height).data;
      let painted=0,colorful=0; for(let i=0;i<rgba.length;i+=4){if(rgba[i+3])painted++; if(Math.max(rgba[i],rgba[i+1],rgba[i+2])-Math.min(rgba[i],rgba[i+1],rgba[i+2])>30&&rgba[i+3])colorful++;}
      return {painted,colorful,ratio:colorful/(canvas.width*canvas.height),dpr:canvas.width/canvas.clientWidth};
    })`);
    assert(pixels.every(p => p.painted > 500 && p.ratio > .01 && Math.abs(p.dpr-dpr) < .1), JSON.stringify(pixels));
    await evaluate('loadData(); new Promise(r=>setTimeout(r,300))');
    assert.equal(await evaluate(`document.getElementById('trend-range').value`),'custom','刷新丢失时间选择');
    assert.equal(await evaluate(`document.getElementById('trend-sector').value`),'gold','刷新丢失板块选择');
    assert.equal(await evaluate(`document.querySelectorAll('.post-item').length`), 1, '刷新重复追加帖子');
    assert.equal(await evaluate('window.injected === true'), false, '帖子 HTML 未转义');
    assert.equal(await evaluate(`document.querySelector('.post-source')?.getAttribute('href')`),
      'https://guba.eastmoney.com/news,sh518880,1.html', '典型帖未保留原帖链接');
    const runStatus = await evaluate(`document.getElementById('mock-banner').textContent`);
    assert(runStatus.includes('Timeout') && runStatus.includes('30') && runStatus.includes('代码审计指纹'), '缺少采集运行状态明细');
    const unsafePost = structuredClone(fixture);
    unsafePost.latest.sectors.gold.top_newbie_posts[0].source_url = 'javascript:alert(1)';
    await evaluate(`renderTopPosts(${JSON.stringify(unsafePost)})`);
    assert.equal(await evaluate(`document.querySelector('.post-source')`), null, '不可信链接被生成为可点击链接');
    assert.equal(await evaluate(`Object.keys(Chart.instances).length`), 2, '刷新泄漏图表');
    dashboardFailure = true;
    await evaluate('loadData(); new Promise(r=>setTimeout(r,300))');
    assert(await evaluate(`document.getElementById('cards').textContent.includes('加载失败')`), '网络失败未显示状态');
    assert.equal(await evaluate(`document.getElementById('signals-panel').textContent.trim()`), '', '网络失败后仍显示旧信号');
    assert.equal(await evaluate(`document.getElementById('daily-summary').textContent.trim()`), '', '网络失败后仍显示旧摘要');
    assert.equal(await evaluate(`document.getElementById('recent-observations').textContent.trim()`), '', '网络失败后仍显示旧近期观察');
    assert.equal(await evaluate(`document.getElementById('quality-overview').textContent.trim()`), '', '网络失败后仍显示旧质量面板');
    assert.equal(await evaluate(`document.getElementById('top-posts').textContent.trim()`), '', '网络失败后仍显示旧帖子');
    assert.equal(await evaluate(`document.getElementById('charts').children.length`), 0, '网络失败后仍显示旧图表');
    assert.equal(await evaluate(`Object.keys(Chart.instances).length`), 0, '网络失败后未销毁旧图表');
    dashboardFailure = false;
    const stale = structuredClone(fixture); stale.latest.provenance.finished_at = '2026-08-08T00:00:00+08:00';
    const view = await evaluate(`productionView(${JSON.stringify(stale)})`);
    assert.equal(view.latest.sectors.gold.index, null);
    assert.equal(view.signals[0].delta, null);
    assert.equal(view.daily_summary.highlights.length, 0, '过期摘要仍显示排名');
    await evaluate(`renderCharts(${JSON.stringify(view)})`);
    assert.equal(await evaluate(`Object.values(Chart.instances)[0].data.datasets[0].data.at(-1)`),45,'过期最新判断不应删除带日期历史');
    await evaluate(`renderRecentObservations(${JSON.stringify(view)});renderQualityOverview(${JSON.stringify(view)})`);
    assert(await evaluate(`document.getElementById('recent-observations').textContent.includes('过期') && !document.getElementById('recent-observations').textContent.includes('买入表达 20')`), '过期样本仍显示方向判断');
    await evaluate(`renderDailySummary(${JSON.stringify(view)})`);
    assert(await evaluate(`document.getElementById('daily-summary').textContent.includes('过期')`), '过期摘要缺少说明');
    const unsafeSummary = structuredClone(fixture); unsafeSummary.daily_summary.highlights[0].evidence[0].source_url = 'javascript:alert(1)';
    await evaluate(`renderDailySummary(${JSON.stringify(unsafeSummary)})`);
    assert.equal(await evaluate(`document.querySelector('#daily-summary .summary-source')`), null, '摘要生成了不可信原帖链接');
    assert.equal(await evaluate('window.injected === true'), false, '摘要原帖文本未转义');
    const unsafeQuality = structuredClone(fixture); unsafeQuality.quality_overview.sectors.gold.reasons = ['<img src=x onerror="window.injected=true">'];
    await evaluate(`renderQualityOverview(${JSON.stringify(unsafeQuality)})`);
    assert.equal(await evaluate('window.injected === true'), false, '质量原因文本未转义');
    await evaluate(`renderDailySummary(${JSON.stringify(fixture)})`);
    assert.equal((await evaluate(`productionView({latest:{sectors:{gold:{index:99}}},record_count:31})`)).latest, null);
    await evaluate('loadData(); new Promise(r=>setTimeout(r,350))');
    await evaluate(`document.querySelector('#daily-summary details').open = true`);
    const shot = await call('Page.captureScreenshot', {format: 'png'});
    await writeFile(join(out, `dashboard-dpr${dpr}.png`), Buffer.from(shot.data, 'base64'));
    console.log(`DPR ${dpr}: PASS`, JSON.stringify(pixels));
  }
  await call('Emulation.setDeviceMetricsOverride', {width: 390, height: 844, deviceScaleFactor: 2, mobile: true});
  await call('Emulation.setPageScaleFactor', {pageScaleFactor:1});
  await evaluate('new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))');
  const mobileLayout = await evaluate(`({inner:innerWidth,client:document.documentElement.clientWidth,visual:visualViewport.width,wide:[...document.querySelectorAll('body *')].filter(e=>e.getBoundingClientRect().right>400).slice(0,8).map(e=>({tag:e.tagName,cls:e.className,w:e.getBoundingClientRect().width,right:e.getBoundingClientRect().right}))})`);
  assert.equal(mobileLayout.inner,390,JSON.stringify(mobileLayout));
  await evaluate('new Promise(r=>setTimeout(r,350))');
  assert(await evaluate(`[...document.querySelectorAll('canvas')].every(canvas => Math.abs(canvas.width/canvas.clientWidth-2)<0.1)`), '手机图表未按设备像素比重绘');
  // 如果工作区已有本地生产快照，补查实际12板块映射在移动端的展示。
  try {
    const actual = JSON.parse(await readFile('src/mom_index/frontend/data/dashboard_data.json', 'utf8'));
    if (actual.instruments && actual.latest) {
      await evaluate(`{const d=productionView(${JSON.stringify(actual)});renderCards(d);renderDataNotice(d);}`);
      assert(await evaluate(`document.getElementById('cards').textContent.includes('159206') && document.getElementById('cards').textContent.includes('159731')`), '实际映射未显示');
    }
  } catch (error) {
    if (error.code !== 'ENOENT') throw error;
  }
  assert(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), '手机横向溢出');
  await evaluate(`renderDailySummary(${JSON.stringify(fixture)}); document.querySelector('#daily-summary details').open = true`);
  await evaluate(`document.querySelector('#quality-overview details').open = true; document.querySelector('#recent-observations details').open = true`);
  assert(await evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), '手机摘要横向溢出');
  const mobileShot = await call('Page.captureScreenshot', {format:'png'});
  await writeFile(join(out,'dashboard-mobile.png'),Buffer.from(mobileShot.data,'base64'));
  const empty = {schema_version: 2, mode: 'production', latest: null, sector_history: {}, price_history: {}, signals: []};
  await evaluate(`{const d=${JSON.stringify(empty)};renderCards(d);renderCharts(d);renderTopPosts(d);renderSignals(d);renderDataNotice(d);renderDailySummary(d);renderRecentObservations(d);renderQualityOverview(d);}`);
  assert(await evaluate(`document.getElementById('daily-summary').textContent.includes('等待')`), '无数据摘要未提示等待');
  assert.equal(await evaluate(`document.querySelectorAll('canvas').length`), 0);
  assert.equal(errors.length, 0, JSON.stringify(errors));
  console.log('PASS: 语法对应的 DOM ID、刷新、过期、旧 JSON 拒绝、转义、空数据、移动端与运行时检查');
} finally {
  if (ws) ws.close();
  chrome.kill();
  server.close();
}
