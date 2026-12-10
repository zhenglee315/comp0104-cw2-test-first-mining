/* Native run diagnostics: never infer timing from research counts. */
(() => {
  "use strict";
  const words = {
    title:["Execution performance","ประสิทธิภาพการประมวลผล","执行性能"],
    intro:["Fresh timings and cache counters from the selected saved run, not extra RQ1 observations.","เวลาและตัวนับแคชที่วัดจริงจากผลการรันที่เลือก ไม่ใช่ข้อมูล RQ1 เพิ่มเติม","来自所选已保存运行的实际耗时及缓存计数，并非新增 RQ1 观察。"],
    unavailable:["This historical run predates native performance measurements. Run the configured analysis with json_performance_metrics=True to collect timings; no timings are reconstructed from counts.","การรันเดิมนี้ยังไม่ได้บันทึกเวลาแต่ละขั้น เปิด json_performance_metrics=True ในการรันครั้งใหม่เพื่อวัดเวลา ไม่คำนวณเวลาจากจำนวนไฟล์","此历史运行未记录原生性能指标。启用 json_performance_metrics=True 完成新运行后收集耗时；不从文件计数重建耗时。"],
    scope:["Total elapsed is for the whole run, up to immutable archive publication preparation. Repository details follow the repository filter; mode/method filters do not divide execution time. Worker spans can overlap or nest: never add them to infer elapsed time.","เวลารวมเป็นของทั้งการรันจนถึงการเตรียมเผยแพร่คลัง รายละเอียดคลังเป็นไปตามตัวกรองคลัง ไม่แบ่งเวลาตามโหมดหรือวิธี ช่วงเวลา worker อาจซ้อนกัน ห้ามนำมาบวกเป็นเวลารวม","总耗时针对整个运行，截止不可变归档发布准备。仓库详情随仓库筛选；模式／方法筛选不拆分耗时。Worker 计时可重叠或嵌套，不能相加推算总耗时。"],
    elapsed:["Elapsed wall time (before archive publication)","เวลาจริง (ก่อนเผยแพร่คลัง)","实际经过时间（归档发布前）"],
    parentCpu:["Parent process CPU time","เวลา CPU ของโปรเซสหลัก","主进程 CPU 时间"],
    repo:["Repository","คลังโค้ด","仓库"],
    scan:["Scan worker time (sum)","เวลาของ worker สแกน (ผลรวม)","扫描 Worker 耗时之和"],
    rq1:["RQ1 worker time","เวลา worker RQ1","RQ1 Worker 耗时"],
    cache:["Safe cache hits","การพบข้อมูลแคชที่ตรวจแล้ว","安全缓存命中"],
    originCache:["Origin group cache hits","การพบแคชกลุ่ม Origin","Origin 组缓存命中"],
    prCache:["PR pair cache hits","การพบแคชคู่ PR","PR 配对缓存命中"],
    stage:["Stage / job","ขั้นตอน / งาน","阶段／任务"],
    calls:["Calls","จำนวนครั้ง","调用次数"],
    wall:["Wall time","เวลาจริง","经过时间"],
    cpu:["Worker CPU time","เวลา CPU ของ worker","Worker CPU 时间"],
    counters:["Measured counters","ตัวนับที่วัดได้","实测计数"],
    parent:["Parent orchestration and output","การจัดงานและผลลัพธ์ของโปรเซสหลัก","主进程调度与输出"],
    details:["Detailed measurements","การวัดโดยละเอียด","详细测量"],
    download:["Original performance JSON","JSON ประสิทธิภาพต้นฉบับ","原始性能 JSON"],
    none:["Not measured","ไม่ได้วัด","未测量"],
    cacheNote:["Cache hits measure work actually reused in this execution. Cached computations do not inherit old execution times. Missing or inconclusive evidence is retried, not promoted to certainty.","การพบแคชหมายถึงงานที่นำมาใช้ซ้ำจริงในรอบนี้ ไม่ใช้เวลาประมวลผลเก่า หลักฐานที่ขาดหรือไม่แน่ชัดจะตรวจใหม่ ไม่ถือว่ายืนยัน","缓存命中是本次实际复用的工作，不继承旧耗时。缺失或不确定的证据重新检查，不提升为确定结果。"],
    initial:["Initial scan","สแกนแรก","初始扫描"],
    comparison:["Comparison scan","สแกนเปรียบเทียบ","比较扫描"],
    automatic:["Automatic","อัตโนมัติ","自动"],
    manual:["Manual","กำหนดเอง","手动"],
    included:["Included","รวมทั้งหมด","纳入"]
  };
  const idx = locale => ({"en":0,"th":1,"zh-CN":2}[locale] ?? 0);
  const tr = (key, locale) => words[key]?.[idx(locale)] ?? key;
  const esc = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[ch]));
  const ok = n => typeof n === "number" && Number.isFinite(n) && n >= 0;
  const duration = (n, locale) => !ok(n) ? tr("none",locale) : n>=3600 ? (n/3600).toLocaleString(locale,{maximumFractionDigits:2})+" h" : n>=60 ? (n/60).toLocaleString(locale,{maximumFractionDigits:2})+" min" : n.toLocaleString(locale,{maximumFractionDigits:3})+" s";
  const num=(n,locale)=>ok(n)?n.toLocaleString(locale):tr("none",locale);
  const sum = values => values.length && values.every(ok) ? values.reduce((a,b)=>a+b,0) : null;
  const counters = (jobs,key) => jobs.some(job=>Object.hasOwn(job?.counters||{},key) ||
      Object.hasOwn(job?.counters||{},key.replace(/hits$/,"misses")))
    ? jobs.reduce((a,b)=>a+(b?.counters?.[key]??0),0) : null;
  function rows(metrics, locale) {
    const stages=Object.entries(metrics?.stages||{}).sort((a,b)=>(b[1]?.wallSeconds??0)-(a[1]?.wallSeconds??0));
    const counts=Object.entries(metrics?.counters||{});
    if(!stages.length&&!counts.length)return '<p class="muted">'+esc(tr("none",locale))+'</p>';
    return (stages.length?'<div class="table-scroll"><table class="data-table"><thead><tr>'+["stage","calls","wall","cpu"].map(k=>'<th scope="col">'+esc(tr(k,locale))+'</th>').join("")+'</tr></thead><tbody>'+stages.map(([key,v])=>'<tr><th scope="row"><code>'+esc(key)+'</code></th><td>'+esc(num(v.calls,locale))+'</td><td>'+esc(duration(v.wallSeconds,locale))+'</td><td>'+esc(duration(v.cpuSeconds,locale))+'</td></tr>').join("")+'</tbody></table></div>':"")+
      (counts.length?'<p class="muted">'+esc(tr("counters",locale))+': '+counts.map(([key,n])=>'<code>'+esc(key)+'</code> '+esc(num(n,locale))).join(" · ")+'</p>':"");
  }
  function render(selection, locale="en") {
    const d=selection?.dataset, m=d?.performanceMetrics;
    const title='<header><h3>'+esc(tr("title",locale))+'</h3></header><p class="section-subtitle">'+esc(tr("intro",locale))+'</p>';
    if(m?.schemaVersion!==1 || d.performanceMetricsSourceKind!=="run-exported" || !Array.isArray(m.repositories))return '<article class="panel perf-panel" data-perf-available="false">'+title+'<p class="muted">'+esc(tr("unavailable",locale))+'</p></article>';
    const repos=m.repositories.filter(row=>selection.repos?.includes(row.repo));
    const headers=["repo","scan","rq1","cache","originCache","prCache"];
    const summary='<div class="table-scroll"><table class="data-table"><thead><tr>'+headers.map(k=>'<th scope="col">'+esc(tr(k,locale))+'</th>').join("")+'</tr></thead><tbody>'+repos.map(r=>{
      const scanTime=sum(r.scans.map(s=>s.metrics?.stages?.scan_total?.wallSeconds));
      const rq1Time=sum(r.rq1.map(s=>s.stages?.rq1_total?.wallSeconds));
      return '<tr data-perf-repo="'+esc(r.repo)+'"><th scope="row">'+esc(r.repo)+'<br><code title="'+esc(r.sha)+'">'+esc(r.sha.slice(0,8))+'</code></th><td>'+esc(duration(scanTime,locale))+'</td><td>'+esc(duration(rq1Time,locale))+'</td><td>'+esc(num(counters(r.rq1,"cache_hits"),locale))+'</td><td>'+esc(num(counters(r.rq1,"origin_cache_hits"),locale))+'</td><td>'+esc(num(counters(r.rq1,"pr_pair_cache_hits"),locale))+'</td></tr>';
    }).join("")+'</tbody></table></div>';
    const details=repos.map(r=>'<details class="perf-detail"><summary><strong>'+esc(r.repo)+'</strong> · '+esc(tr("details",locale))+'</summary>'+r.scans.map(s=>'<h4>'+esc(tr(s.phase,locale))+' · '+esc(tr(s.policy,locale))+'</h4>'+rows(s.metrics,locale)).join("")+r.rq1.map((job,i)=>'<h4>RQ1 · '+esc(i+1)+'</h4>'+rows(job,locale)).join("")+'</details>').join("");
    const href=d.performanceMetricsSource;
    const link=typeof href==="string"&&/^web\/data\/\d{4}_\d{2}_\d{2}_v\d+\/performance_metrics\.json$/.test(href)?'<a href="'+esc(href)+'">'+esc(tr("download",locale))+' ↗</a>':"";
    return '<article class="panel perf-panel" data-perf-available="true">'+title+'<p><strong>'+esc(tr("elapsed",locale))+': '+esc(duration(m.wallSeconds,locale))+'</strong> · '+esc(tr("parentCpu",locale))+': '+esc(duration(m.parentCpuSeconds,locale))+'</p><p class="muted">'+esc(tr("scope",locale))+'</p>'+summary+'<p class="muted">'+esc(tr("cacheNote",locale))+'</p>'+details+'<details class="perf-detail"><summary>'+esc(tr("parent",locale))+'</summary>'+rows(m.parent,locale)+'</details>'+link+'</article>';
  }
  window.RQ1_PERFORMANCE={render};
})();
