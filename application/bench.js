"use strict";
const $=id=>document.getElementById(id), labels={uniform:"Uniform",zipf:"Zipf",phase:"Rotating hot keys","operator-csv":"Local CSV",
  "spc-window-1":"SPC rows 1–4,096","spc-window-2":"SPC rows 4,097–8,192",fifo:"FIFO",scan_lru:"Scan-LRU",scan_lfu:"Scan-LFU",
  routeage_2route:"RouteAge: two routes",routeage_1route:"RouteAge: one route",routeage_no_read_refresh:"RouteAge: no read refresh"};
labels["spc-later-1"]="SPC rows 32,769–34,816";labels["spc-later-2"]="SPC rows 65,537–67,584";labels["spc-later-3"]="SPC rows 131,073–133,120";
labels["spc-financial2-1"]="Financial2 rows 1–2,048";labels["spc-financial2-2"]="Financial2 rows 8,193–10,240";labels["spc-financial2-3"]="Financial2 rows 16,385–18,432";
labels.handoff="Shared task handoff";labels.fanout="Isolated agent fan-out";
const nf=new Intl.NumberFormat("en-US",{maximumFractionDigits:2});
const show=v=>v==null?"Unavailable":nf.format(v);
const title=v=>labels[v]||v;
const label=(x,y,s)=>{const n=node("text",{x,y,fill:"#cfe2f2","font-size":13});n.textContent=s;return n;};
const status=(s,error=false)=>{$("status").textContent=s;$("status").className=error?"error":"";};
const row=(id,values)=>{const tr=document.createElement("tr");values.forEach((v,i)=>{const td=document.createElement(i?"td":"th");td.textContent=v;if(!i)td.scope="row";tr.append(td);});$(id).append(tr);};
function node(k,v){const n=document.createElementNS("http://www.w3.org/2000/svg",k);for(const [a,b] of Object.entries(v))n.setAttribute(a,b);return n;}
const selected=name=>[...document.querySelectorAll("input[name="+name+"]:checked")].map(x=>x.value);
let report=null,reportText=null,busy=false;
function clear(){
  report=null;reportText=null;$("transfer-detail").hidden=true;$("sensitivity").replaceChildren();
  for(const id of ["pairs","timings","chart","focus"])$(id).replaceChildren();
  for(const id of ["scope","digest"])$(id).textContent="";
  $("overview").textContent="No current comparison.";
  $("focus").disabled=$("export").disabled=true;
}
function chart(rows){
  const svg=$("chart");svg.replaceChildren();
  const available=rows.filter(a=>a.mean_known_delta_pp!==null);
  if(!available.length){svg.append(label(20,24,"No paired known-read denominator."));return;}
  const bound=Math.max(1,...available.flatMap(a=>[a.mean_known_delta_pp,...(a.bootstrap_95_pct_seed_interval_pp||[])].map(Math.abs)));
  const scale=x=>334+(x/bound)*180;
  svg.append(label(145,25,show(-bound)+" pp"),label(325,25,"0"),label(505,25,show(bound)+" pp"),
     node("line",{x1:334,x2:334,y1:32,y2:157,stroke:"#8297ab","stroke-width":1}));
  rows.forEach((r,i)=>{
    const y=52+45*i,v=r.mean_known_delta_pp,ci=r.bootstrap_95_pct_seed_interval_pp;
    svg.append(label(12,y+4,title(r.against)));
    if(v===null){svg.append(label(170,y+4,"Unavailable"));return;}
    if(ci){
      const [lo,hi]=ci.map(scale);svg.append(node("line",{x1:lo,x2:hi,y1:y,y2:y,stroke:"#ffc989","stroke-width":2}),
       ...[lo,hi].map(x=>node("line",{x1:x,x2:x,y1:y-5,y2:y+5,stroke:"#ffc989"})));
    }
    svg.append(node("circle",{cx:scale(v),cy:y,r:5,fill:"#92e5db","data-policy":r.against}));
  });
  svg.append(label(12,177,"Dot: paired mean · amber whisker: synthetic-seed interval, when available"));
}
function focus(){
  const [work,slots]=JSON.parse($("focus").value);
  const all=report.results;
  chart(all.comparisons.filter(r=>r.slots===slots&&r.workload===work));
  $("timings").replaceChildren();
  const timing=report.timing_summary.filter(t=>t.workload===work&&t.slots===slots);
  const results=all.runs.filter(r=>r.workload===work&&r.slots===slots);
  const counted=new Map(report.operational_work.rows.filter(x=>x.workload===work&&x.slots===slots).map(x=>[x.arm,x]));
  const sum=(rows,k)=>rows.reduce((acc,r)=>acc+r[k],0);
  for(const t of timing){
    const rows=results.filter(r=>r.arm===t.arm);
    const known=sum(rows,"known_reads"), req=sum(rows,"requests"), work=counted.get(t.arm);
    row("timings",[title(t.arm),show(rows[0].packed_bytes),show(known),known?show(100*sum(rows,"exact_known")/known)+"%":"Unavailable",
      show(Math.max(...rows.map(r=>r.max_read_probes))),req?show(sum(rows,"read_slot_probes")/req):"Unavailable",
      show(work.write_slot_probes),show(work.source_writes),show(work.miss_admissions),
      work.write_path_calls?show(work.write_slot_probes/work.write_path_calls):"Unavailable",show(work.source_events),
      work.source_events?show(work.total_slot_probes/work.source_events):"Unavailable",
      show(sum(rows,"packed_record_writes")),show(t.median_ms)+" ["+show(t.min_ms)+"–"+show(t.max_ms)+"]"]);
  }
  const r=results[0],s=r.source;
  $("scope").textContent=s.rows_1_indexed?"CC BY 4.0 • "+(s.compressed_range_sha256?"UMass Financial2 prefix":"UMass WebSearch1")+" • "+show(s.distinct_keys)+" projected keys / "+
    show(s.events)+" requests and source writes combined. "+s.scope+" Known reads "+show(r.known_reads)+" for this window; fixed trace values are descriptive only.":
    s.kind+" · "+results.filter(x=>x.arm===r.arm).length+" pass(es) per policy and selected budget. Raw trace tokens are not exported.";
}
function render(){
  const r=report.results;
  const transfer=r.frozen_transfer;
  if(transfer){
    const d=transfer.diagnostics;
    $("transfer-detail").hidden=false;
    $("transfer-verdict").textContent=(d.overall_passed?"PASS":"FAIL")+" on these predeclared synthetic transfer workloads. "+
      Object.entries(d.by_workload).map(([name,v])=>title(name)+": "+(v.passed?"pass":"fail")).join(" · ")+
      ". No change to the separately locked +10 pp failure.";
    $("protocol-hash").textContent="Frozen protocol SHA-256: "+transfer.protocol_sha256;
    for(const e of d.comparisons)row("sensitivity",[title(e.workload),title(e.against),e.positive+" / "+e.tie+" / "+e.negative,
      e.leave_one_out_mean_range_pp.map(show).join(" to "),show(e.routeage_median_inspections_per_event)+
      " vs "+show(e.comparison_median_inspections_per_event)]);
  }
  $("overview").textContent=r.runs.length+" equal-byte scoring passes across "+new Set(r.runs.map(x=>x.workload)).size+" workload(s). "+r.scope;
  for(const a of r.comparisons)row("pairs",[title(a.workload),a.slots,title(a.against),a.pairs,show(a.mean_known_delta_pp),
    a.bootstrap_95_pct_seed_interval_pp?.map(show).join(" to ")||"Unavailable"]);
  const options=new Map();
  for(const x of r.runs)options.set(JSON.stringify([x.workload,x.slots]),title(x.workload)+" · "+x.slots+" slots");
  for(const [key,name] of options){const opt=document.createElement("option");opt.value=key;opt.textContent=name;$("focus").append(opt);}
  $("focus").disabled=$("export").disabled=false;
  $("digest").textContent="Structure SHA-256 (excludes timings): "+report.results_sha256+" · Work summary SHA-256: "+report.operational_work_sha256;
  focus();
}
function setup(){
  const mode=$("mode").value;
  $("transfer-note").hidden=mode!=="transfer";
  $("capacities").hidden=$("capacities").disabled=(mode==="transfer"||mode==="spc-later"||mode==="spc-financial2");
  $("generated").hidden=$("generated").disabled=mode!=="generated";
  $("trace").hidden=mode!=="csv";$("file").disabled=mode!=="csv";
}
$("mode").onchange=setup;
$("config").oninput=()=>{if(report){clear();status("Settings changed. Run again to export current evidence.");}};
$("focus").onchange=focus;
$("config").onsubmit=async e=>{
  e.preventDefault();if(busy)return;busy=true;$("run").disabled=true;clear();status("Scoring matched cases locally…");
  try{
    const mode=$("mode").value, payload=mode==="transfer"?{mode}:{mode,capacities:(mode==="spc-later"||mode==="spc-financial2")?[16,64,128]:selected("capacity").map(Number)};
    $("setup").disabled=true;
    if(mode==="generated"){
      const seeds=$("seeds").value.split(",").map(x=>x.trim());
      if(seeds.some(x=>!/^\d+$/.test(x)))throw Error("Seeds must be unsigned integers separated by commas.");
      Object.assign(payload,{seeds:seeds.map(Number),regimes:selected("workload"),events:$("events").valueAsNumber,keys:$("keys").valueAsNumber});
    }
    if(mode==="csv"){
      const f=$("file").files[0];
      if(!f||!f.size||f.size>1048576)throw Error("Choose an approved nonempty CSV trace up to 1 MiB.");
      payload.file=await new Promise((ok,no)=>{const r=new FileReader();r.onload=()=>ok(r.result.split(",")[1]);r.onerror=no;r.readAsDataURL(f);});
    }
    const response=await fetch("/run",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify(payload)});
    const raw=await response.text(),value=JSON.parse(raw);
    if(!response.ok)throw Error(value.error);
    report=value;reportText=raw;render();status("Benchmark complete.");
  }catch(e){clear();status(e.message||"Failed to score benchmark.",true);}
  finally{busy=false;$("setup").disabled=$("run").disabled=false;setup();}
};
$("export").onclick=()=>{
  if(!report||reportText===null)return;
  // Do not re-encode scores in JS: 0.0 → 0 can invalidate the server evidence hash.
  const a=document.createElement("a"),url=URL.createObjectURL(new Blob([reportText],{type:"application/json"}));
  a.href=url;a.download="routeage-audit.json";document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
};
(async()=>{try{const state=await(await fetch("/state")).json();if(state.spc_financial2)$("spc-financial2").disabled=false;if(state.spc_later)$("spc-later").disabled=false;if(state.spc){$("spc").disabled=false;$("spc").textContent="Verified UMass SPC archival windows";}}catch{status("Server unavailable.",true);}setup();})();
