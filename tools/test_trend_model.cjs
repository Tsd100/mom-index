const assert = require('node:assert/strict');
const {compareWindows,buildTrend,valueFor,qualityExplanation} = require('../src/mom_index/frontend/trend-model.js');
const point=(date,index=40,definition='v1')=>({date,index,definition_id:definition,quality:{status:'ok',valid_count:35},details:{mom_buy_index:22,mom_sell_index:11}});
const data={sector_history:{gold:[point('2026-11-01'),point('2026-11-03',55)]},price_history:{gold:[{date:'2026-11-02',price:9}]}};
{
  const latest={date:'2026-11-05',sectors:{gold:{}}};
  const history=[...data.sector_history.gold,point('2026-11-04',45,'v2'),point('2026-11-05',50,'v2')];
  const summary=compareWindows({latest,sector_history:{gold:history}});
  assert.equal(summary.rows[0].missing,3);
  assert.equal(summary.totals[0].count,4);
  assert.equal(summary.totals[0].changes,1);
  assert.equal(summary.totals[0].mean,5);
  assert.equal(summary.totals[1].mean,null);
  assert.equal(compareWindows({},7),null);
  const stale=summary.dates.map(date=>({date,quality:{status:'stale'},definition_id:'v2'}));
  assert.equal(compareWindows({latest,sector_history:{gold:stale}}).rows[0].gap,7);
}
const options={sector:'gold',range:'custom',start:'2026-11-01',end:'2026-11-03',metric:'index'};
let view=buildTrend(data,options,'2026-11-08');
assert.deepEqual(view.dates,['2026-11-01','2026-11-02','2026-11-03']);
assert.deepEqual(view.values,[40,null,55]);
assert.deepEqual(view.samples,[35,null,35]);
assert.equal(view.comparison,null,'缺采集日不能计算跨缺口变化');
data.sector_history.gold.splice(1,0,point('2026-11-02',45));
view=buildTrend(data,options,'2026-11-08');
assert.equal(view.comparison.delta,15);
assert.equal(view.comparison.from,'2026-11-01');
data.sector_history.gold[1].definition_id='old';
assert.equal(buildTrend(data,options,'2026-11-08').comparison,null);
data.sector_history.gold[1].quality.status='stale';
assert.equal(buildTrend(data,options,'2026-11-08').values[1],null);
assert.equal(buildTrend(data,{...options,metric:'buy'},'2026-11-08').values[0],22);
assert.equal(buildTrend(data,{...options,metric:'sell'},'2026-11-08').values[0],11);
assert.equal(buildTrend(data,{...options,range:'90'},'2026-11-08').dates.length,90);
assert(buildTrend(data,{...options,start:'2026-11-04'},'2026-11-08').error);
assert(buildTrend(data,{...options,start:'2026-02-30'},'2026-11-08').error);
assert(buildTrend(data,{...options,end:'2026-11-09'},'2026-11-08').error);
assert.equal(buildTrend({}, {sector:'gold',range:'7',metric:'index'},'2026-11-08').dates.length,7);
assert.equal(buildTrend(data,{...options,range:'all'},'2026-11-08').dates[0],'2026-11-01');
console.log('PASS: trend ranges, gaps, quality, definitions, metrics and empty history');
const mapped={instruments:{gold:{etf:'518880'}},sector_history:{gold:[{...point('2026-11-01'),instrument:{etf:'old'}},
  {...point('2026-11-03'),instrument:{etf:'518880'}}]},price_history:{gold:[{date:'2026-11-01',price:9},{date:'2026-11-02',price:9},{date:'2026-11-03',price:10}]}};
assert.deepEqual(buildTrend(mapped,options,'2026-11-08').prices,[null,null,10]);

const recent = {index:null,definition_id:'v1',quality:{status:'stale',collection_status:'ok',valid_count:228,valid_fresh_count:108},
  recent_observation:{status:'ok',version:'recent-updated-v1',time_basis:'list_updated_at_not_publication',window_hours:24,
    recent_count:108,valid_count:228,directions:{buy:54,sell:27,neutral:27}}};
assert.equal(valueFor(recent,'index'),null);
assert.equal(valueFor(recent,'recentCount'),108);
assert.equal(valueFor(recent,'recentRatio'),47.37);
assert.equal(valueFor(recent,'recentBuy'),50);
assert.equal(valueFor(recent,'recentSell'),25);
assert.equal(valueFor(recent,'recentNeutral'),25);
assert.match(qualityExplanation(recent),/108\/228（47.4%）/);
assert.match(qualityExplanation({quality:{status:'collection_failed',collection_error_type:'IdentityChallengeError'}}),/身份核验/);
const insufficient = {...recent,recent_observation:{...recent.recent_observation,status:'insufficient',recent_count:20}};
assert.equal(valueFor(insufficient,'recentCount'),20);
assert.equal(valueFor(insufficient,'recentBuy'),null);
data.sector_history.gold=[{...recent,date:options.start},{...recent,date:'2026-11-02',
  recent_observation:{...recent.recent_observation,time_basis:'publication'}},{...recent,date:options.end}];
assert.equal(buildTrend(data,{...options,metric:'recentBuy'},'2026-11-08').comparison,null);
const failed = {...recent,quality:{status:'collection_failed'}};
assert.equal(valueFor(failed,'recentCount'),null);

// Older production snapshots suppress the index but retain its unrounded contributions.
const staleSnapshot = {...recent, score_components:{version:'weighted-features-v1',
  values:{feature_share:5.125,feature_strength:8,emotion_extremity:2,feature_purity:2.125}}};
assert.equal(valueFor(staleSnapshot,'snapshot'),17.2);
assert.equal(valueFor(staleSnapshot,'index'),null);
assert.equal(valueFor({...staleSnapshot,quality:{...staleSnapshot.quality,collection_status:'partial'}},'snapshot'),null);
assert.equal(valueFor({...staleSnapshot,quality:{...staleSnapshot.quality,status:'unknown_time'}},'snapshot'),null);
assert.equal(valueFor({...staleSnapshot,quality:{...staleSnapshot.quality,valid_count:29}},'snapshot'),null);
assert.equal(valueFor({...staleSnapshot,score_components:{...staleSnapshot.score_components,version:'other'}},'snapshot'),null);
assert.equal(valueFor({...staleSnapshot,definition_id:null},'snapshot'),null);
assert.equal(valueFor(recent,'snapshot'),null);
data.sector_history.gold = [point(options.start), {...staleSnapshot,date:'2026-11-02'}, point(options.end,55)];
const snapshotView=buildTrend(data,{...options,metric:'snapshot'},'2026-11-08');
assert.deepEqual(snapshotView.values,[40,17.2,55]);
assert.equal(snapshotView.staleCount,1);
assert.equal(snapshotView.comparison,null,'样本偏旧的评分不参与区间变化');
assert.deepEqual(buildTrend(data,options,'2026-11-08').values,[40,null,55]);

const axisData={sector_history:{
  gold:[point('2026-11-01',17)],
  chip:[point('2026-11-01',21.2),point('2026-11-07',90)],
}};
const scoreOptions={...options,metric:'snapshot'};
assert.equal(buildTrend(axisData,scoreOptions,'2026-11-08').scoreAxisMax,30);
axisData.sector_history.chip[0].index=37.2;
assert.equal(buildTrend(axisData,scoreOptions,'2026-11-08').scoreAxisMax,40);
assert.equal(buildTrend(axisData,{...scoreOptions,sector:'chip'},'2026-11-08').scoreAxisMax,40);
assert.equal(buildTrend(axisData,{...scoreOptions,metric:'recentRatio'},'2026-11-08').scoreAxisMax,undefined);
assert.equal(valueFor({...staleSnapshot,quality:{...staleSnapshot.quality,valid_fresh_count:0}},'snapshot'),null);
assert.equal(valueFor({...staleSnapshot,quality:{...staleSnapshot.quality,valid_fresh_count:undefined}},'snapshot'),null);
const windowPoint={...staleSnapshot,window_scores:{72:{version:'snapshot-window-v1',score:32,count:30,status:'ok'}}};
assert.equal(valueFor(windowPoint,'window72'),32);
assert.equal(valueFor(windowPoint,'window24'),null);
assert.equal(valueFor({...windowPoint,quality:{collection_status:'failed'}},'window72'),null);
windowPoint.window_scores[72].count=29;
assert.equal(valueFor(windowPoint,'window72'),null);
const {replayFrame}=require('../src/mom_index/frontend/trend-model.js');
const archive={sector_history:{gold:[point('2026-12-01',34),point('2026-12-02',50),point('2026-12-03',99,'v2'),point('2026-12-05',31,'v2')]}};
assert.equal(replayFrame(archive,'2026-12-02').ranking[0].delta,16);
assert.equal(replayFrame(archive,'2026-12-02').rows[0].values.at(-1),50);
assert.equal(replayFrame(archive,'2026-12-03').ranking.length,0);
assert.equal(replayFrame(archive,'2026-12-05').ranking.length,0);
assert.equal(replayFrame(archive,'2026-12-05').rows[0].values.at(-2),null);
