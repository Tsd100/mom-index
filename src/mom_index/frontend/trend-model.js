/* Shared by browser and offline regression checks. No network or DOM access. */
(function(root) {
  const dayMs = 86400000;
  const metrics = {
    window24:{label:'24 小时评分',unit:'分',hours:24},
    window72:{label:'72 小时评分',unit:'分',hours:72},
    window168:{label:'7 天评分',unit:'分',hours:168},
    snapshot:{label:'样本观察评分',unit:'分'},
    index:{label:'综合指数',unit:'分'},
    buy:{label:'买入表达评分',unit:'分'},
    sell:{label:'卖出表达评分',unit:'分'},
    recentCount:{label:'近期有效样本量',unit:'条',recent:true},
    recentRatio:{label:'近期样本占比',unit:'%',recent:true},
    recentBuy:{label:'近期买入表达占比',unit:'%',recent:true,direction:'buy'},
    recentSell:{label:'近期卖出表达占比',unit:'%',recent:true,direction:'sell'},
    recentNeutral:{label:'近期方向未确认占比',unit:'%',recent:true,direction:'neutral'},
  };
  function metricDefinition(point,metric) {
    if (!point?.definition_id) return null;
    const hours = metrics[metric]?.hours;
    if (hours) {
      const node = point.window_scores?.[hours];
      return node?.version ? JSON.stringify([point.definition_id,node.version,hours]) : null;
    }
    if (!metrics[metric]?.recent) return point.definition_id;
    const observation = point.recent_observation;
    if (!observation?.version || !observation.time_basis || !observation.window_hours) return null;
    return JSON.stringify([point.definition_id,observation.version,observation.time_basis,observation.window_hours]);
  }
  function validDay(day) {
    return typeof day === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(day) &&
      Number.isFinite(Date.parse(day)) && new Date(day).toISOString().slice(0,10) === day;
  }
  function offset(day,n) { return new Date(Date.parse(day)+n*dayMs).toISOString().slice(0,10); }
  function todayShanghai() {
    const parts = new Intl.DateTimeFormat('en',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
    const get = type => parts.find(p=>p.type===type).value;
    return `${get('year')}-${get('month')}-${get('day')}`;
  }
  function snapshotValue(point) {
    if (point?.quality?.valid_fresh_count === 0) return null;
    if (point?.quality?.status === 'ok') return valueFor(point,'index');
    const q = point?.quality;
    const components = point?.score_components;
    if (q?.status !== 'stale' || q.collection_status !== 'ok' || q.failed_sources?.length
        || !Number.isInteger(q.valid_fresh_count) || q.valid_fresh_count <= 0 || q.valid_fresh_count > q.valid_count
        || !Number.isInteger(q.valid_count) || q.valid_count < 30 || !point.definition_id
        || components?.version !== 'weighted-features-v1') return null;

    // Older snapshots retain the unrounded weighted contributions even when the formal score is null.
    const values = components.values;
    const parts = ['feature_share','feature_strength','emotion_extremity','feature_purity'].map(key=>values?.[key]);
    if (!parts.every(value=>Number.isFinite(value) && value >= 0)) return null;
    const score = Math.min(100, parts.reduce((total, part)=>total + part));
    // Match Python round(score, 1) for the exactly representable quarter-point ties.
    return Number.isInteger(score * 4) && !Number.isInteger(score * 2)
      ? Math.round(score * 5) / 5 : Number(score.toFixed(1));
  }
  function valueFor(point,metric) {
    if (metric === 'snapshot') return snapshotValue(point);
    const hours = metrics[metric]?.hours;
    if (hours) {
      const item = point?.window_scores?.[hours];
      const q = point?.quality;
      return point?.definition_id && item?.version === 'snapshot-window-v1' &&
        q?.collection_status === 'ok' && !q.failed_sources?.length && q.status !== 'collection_failed' &&
        item.status === 'ok' && Number.isInteger(item.count) && item.count >= 30 &&
        Number.isFinite(item.score) && item.score >= 0 && item.score <= 100 ? item.score : null;
    }
    if (metrics[metric]?.recent) {
      const o = point?.recent_observation;
      if (!o || !['ok','insufficient'].includes(o.status) || point.quality?.status === 'collection_failed') return null;
      if (!Number.isInteger(o.recent_count) || !Number.isInteger(o.valid_count)
          || o.recent_count < 0 || o.recent_count > o.valid_count) return null;
      if (metric === 'recentCount') return o.recent_count;
      if (metric === 'recentRatio') return o.valid_count > 0 ? Math.round(o.recent_count / o.valid_count * 10000) / 100 : null;
      if (o.status !== 'ok' || !o.recent_count) return null;
      const counts = ['buy','sell','neutral'].map(key=>o.directions?.[key]);
      if (!counts.every(count=>Number.isInteger(count) && count >= 0) || counts.reduce((a,b)=>a+b,0) !== o.recent_count) return null;
      return Math.round(o.directions[metrics[metric].direction] / o.recent_count * 10000) / 100;
    }
    if (!point || point.quality?.status !== 'ok' || !Number.isFinite(point.index)) return null;
    const value = metric === 'index' ? point.index : point.details?.[metric === 'buy' ? 'mom_buy_index' : 'mom_sell_index'];
    return Number.isFinite(value) ? value : null;
  }
  function qualityExplanation(point,source) {
    const q = point?.quality;
    if (!q || !q.status) return '未记录样本质量';
    if (q.status === 'stale' && q.valid_fresh_count === 0) {
      return '24 小时内没有有效更新，观察评分留空。';
    }
    if (q.status === 'stale' && Number.isFinite(q.valid_fresh_count) && q.valid_count > 0) {
      const ratio = (q.valid_fresh_count / q.valid_count * 100).toFixed(1);
      const prefix = q.collection_status === 'ok' ? '抓取成功，' : '';
      return `${prefix}近期有效样本 ${q.valid_fresh_count}/${q.valid_count}（${ratio}%），实际占比低于 50%。`;
    }
    if (q.status === 'collection_failed' && (source?.error_type || q.collection_error_type) === 'IdentityChallengeError') {
      return '股吧要求身份核验，暂停该板块采集。';
    }
    if (q.status === 'ok') return '正式指数样本质量合格。';
    return (q.reasons || []).join('；') || '采集或样本质量未通过检查。';
  }
  function scoreAxisMax(history, metric, start, end) {
    let peak = 30;
    // Use the same scale for every board in the chosen metric and date range.
    for (const records of Object.values(history || {})) {
      for (const point of records) {
        if (validDay(point.date) && point.date >= start && point.date <= end) {
          const value = valueFor(point, metric);
          if (value !== null) peak = Math.max(peak, value);
        }
      }
    }
    return Math.ceil(peak / 10) * 10;
  }
  function buildTrend(data,options,today=todayShanghai()) {
    const records = (data.sector_history?.[options.sector] || []).filter(p=>validDay(p.date));
    const prices = (data.price_history?.[options.sector] || []).filter(p=>validDay(p.date));
    let end = options.range === 'custom' ? options.end : today;
    let start = options.range === 'custom' ? options.start : offset(today,-(Number(options.range)||30)+1);
    if (options.range === 'all') start = [...records,...prices].map(p=>p.date).filter(d=>d<=today).sort()[0] || today;
    if (!validDay(start) || !validDay(end) || start>end || end>today || (Date.parse(end)-Date.parse(start))/dayMs>3660) {
      return {error:'请选择有效日期：开始不晚于结束，结束不晚于今天，范围不超过十年。',dates:[],values:[],samples:[],points:[],prices:[]};
    }
    const byDay = new Map(records.map(p=>[p.date,p]));
    const priceByDay = new Map(prices.map(p=>[p.date,p.price]));
    const captured = [...records].sort((a,b)=>a.date.localeCompare(b.date));
    const currentEtf = data.instruments?.[options.sector]?.etf;
    const dates = [];
    for (let day=start;day<=end;day=offset(day,1)) dates.push(day);
    const points = dates.map(date=>byDay.get(date) || {date,index:null,missing:true});
    const metric = Object.hasOwn(metrics,options.metric) ? options.metric : 'snapshot';
    const values = points.map(p=>valueFor(p,metric));
    const samples = points.map(p=>Number.isFinite(p.quality?.valid_count) ? p.quality.valid_count : null);
    const valid = values.map((value,i)=>value === null ? -1 : i).filter(i=>i>=0);
    const staleCount = metric === 'snapshot' ? valid.filter(i=>points[i].quality.status === 'stale').length : 0;
    let comparison = null;
    if (valid.length>=2 && staleCount===0) {
      const first=valid[0],last=valid[valid.length-1],definition=metricDefinition(points[first],metric);
      if (definition && points.slice(first,last+1).every((p,i)=>metricDefinition(p,metric)===definition && values[first+i]!==null)) {
        const precision = metrics[metric].recent ? 100 : 10;
        comparison={from:dates[first],to:dates[last],delta:Math.round((values[last]-values[first])*precision)/precision};
      }
    }
    return {start,end,dates,points,values,samples,comparison,metric,...metrics[metric],
      scoreAxisMax:metrics[metric].unit === '分' ? scoreAxisMax(data.sector_history,metric,start,end) : undefined,
      recordedCount:points.filter(p=>!p.missing).length,validCount:valid.length,staleCount,
      prices:dates.map(date=>{
        const anchor=captured.filter(point=>point.date<=date).at(-1) || captured[0];
        const node=prices.find(point=>point.date===date);
        return currentEtf && anchor?.instrument?.etf===currentEtf && (!node?.etf || node.etf===currentEtf)
          && Number.isFinite(priceByDay.get(date)) ? priceByDay.get(date) : null;
      })};
  }
  function replayFrame(data,end,metric='index'){
    if (!validDay(end) || !['index','recentCount','recentBuy','window24','window72','window168'].includes(metric))
      throw new Error('无效回放参数');
    const dates=Array.from({length:14},(_,i)=>offset(end,i-13));
    const rows=Object.entries(data.sector_history || {}).map(([key,history])=>{
      const byDay=new Map(history.filter(p=>p.date<=end).map(p=>[p.date,p]));
      const points=dates.map(day=>byDay.get(day));
      const values=points.map(p=>p ? valueFor(p,metric) : null);
      const ids=points.map(p=>metricDefinition(p,metric));
      const join=values.map((v,i)=>i>0 && v!==null && values[i-1]!==null && !!ids[i] && ids[i]===ids[i-1]);
      const delta=join.at(-1) ? Number((values.at(-1)-values.at(-2)).toFixed(2)) : null;
      return {key,values,join,delta};
    });
    return {dates,rows,ranking:rows.filter(r=>r.delta!==null).sort((a,b)=>b.delta-a.delta),
            label:metrics[metric].label,unit:metrics[metric].unit};
  }
  // Use calendar days so a missing collection cannot disappear from the denominator.
  function compareWindows(data, days=7) {
    const end=data.latest?.date;
    if (!validDay(end) || ![7,14,30].includes(days)) return null;
    const dates=Array.from({length:days},(_,i)=>offset(end,i+1-days));
    const metrics=['index','window24','window72','window168'];
    const rows=Object.keys(data.latest.sectors || {}).map(key=>{
      const history=new Map((data.sector_history?.[key] || []).map(p=>[p.date,p]));
      const points=dates.map(d=>history.get(d));
      const cells=metrics.map(metric=>{
        const values=points.map(p=>p ? valueFor(p,metric) : null);
        let changes=0, sum=0;
        for(let i=1;i<days;i++){
          const id=metricDefinition(points[i],metric);
          if(id && id===metricDefinition(points[i-1],metric) && values[i]!=null && values[i-1]!=null){
            sum+=Math.abs(values[i]-values[i-1]);changes++;
          }
        }
        return {value:values.at(-1),count:values.filter(v=>v!=null).length,changes,sum};
      });
      let gap=0;
      for(let i=days-1;i>=0 && points[i] && valueFor(points[i],'index')==null;i--) gap++;
      return {key,cells,gap,missing:points.filter(p=>!p).length};
    });
    const totals=metrics.map((metric,i)=>{
      const cells=rows.map(row=>row.cells[i]);
      const changes=cells.reduce((n,c)=>n+c.changes,0);
      return {metric,today:cells.filter(c=>c.value!=null).length,
        count:cells.reduce((n,c)=>n+c.count,0),changes,
        mean:changes ? cells.reduce((n,c)=>n+c.sum,0)/changes : null};
    });
    return {dates,rows,totals};
  }
  const api={compareWindows,validDay,replayFrame,buildTrend,todayShanghai,valueFor,metricDefinition,qualityExplanation};
  root.TrendModel=api;
  if (typeof module !== 'undefined' && module.exports) module.exports=api;
})(globalThis);
