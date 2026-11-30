/* Preserve inspection state and patch changed values without replacing panels. */
(() => {
  'use strict';
  const status=document.getElementById('monitor-refresh-status');
  if(!status || document.body.dataset.monitorMode!=='live') return;
  const host=document.getElementById('monitor-metrics');
  let active=false,lastAt=-Infinity,lastScope='',applied='';
  const ui=new Set(['hidden','aria-pressed','open','data-selected','data-signature','data-detail-signature']);
  const owned='[data-an-time], #an-chart, .mp-chart, #an-timeline-title, #an-timeline, #an-account-title, #an-speed, #an-route, #an-results, #an-purchase-timeline, #sd-common-detail';
  function key(n) {
    if(n.nodeType!==1) return null;
    if(n.id) return 'id:'+n.id;
    for(const a of ['data-preview-view','data-an-panel','data-an-mode','data-an-event','data-an-user','data-sd-metric','data-detection-stage'])
      if(n.hasAttribute(a)) return a+':'+n.getAttribute(a);
    if(n.tagName==='TR') {const b=n.querySelector('[data-an-event], [data-an-user]');if(b)return key(b);}
    return null;
  }
  function patch(old,next) {
    if(old.nodeType!==next.nodeType || old.nodeName!==next.nodeName) {old.replaceWith(next.cloneNode(true));return;}
    if(old.nodeType!==1) {if(old.nodeValue!==next.nodeValue)old.nodeValue=next.nodeValue;return;}
    if(old.matches(owned)) return;
    for(const a of [...old.attributes]) if(!ui.has(a.name)&&!next.hasAttribute(a.name))old.removeAttribute(a.name);
    for(const a of next.attributes) if(!ui.has(a.name)&&old.getAttribute(a.name)!==a.value)old.setAttribute(a.name,a.value);
    if(old.matches('input,select,textarea')) return;
    const keyed=new Map([...old.childNodes].map(n=>[key(n),n]).filter(([k])=>k)),used=new Set();
    let position=old.firstChild;
    for(const child of next.childNodes) {
      const identity=key(child);
      let match=identity?keyed.get(identity):position;
      if(match&&(used.has(match)||(!identity&&key(match))))match=null;
      if(!match){match=child.cloneNode(true);old.insertBefore(match,position);}
      else {
        if(match!==position)old.insertBefore(match,position);
        if(match.nodeType!==child.nodeType||match.nodeName!==child.nodeName){const replacement=child.cloneNode(true);match.replaceWith(replacement);match=replacement;}
        else patch(match,child);
      }
      used.add(match);position=match.nextSibling;
    }
    for(const child of [...old.childNodes])if(!used.has(child))child.remove();
  }
  function cadence(){return location.hash!=='#anomaly'?1000:new URLSearchParams(location.search).get('anomaly_mode')==='post'?15000:5000;}
  async function refresh(force=false) {
    const scope=location.search+'|'+location.hash;
    if(active||document.hidden||(!force&&scope===lastScope&&Date.now()-lastAt<cadence()))return;
    active=true;lastAt=Date.now();lastScope=scope;
    const controller=new AbortController(),timeout=setTimeout(()=>controller.abort(),10000);
    try {
      const url=new URL(status.dataset.url,location.origin);url.search=location.search;
      const response=await fetch(url,{credentials:'same-origin',cache:'no-store',redirect:'error',signal:controller.signal});
      if(!response.ok)throw new Error('metrics unavailable');
      const html=await response.text();if(location.search+'|'+location.hash!==scope)return;
      const doc=new DOMParser().parseFromString(html,'text/html'),data=doc.querySelector('[data-metrics-data]');
      if(!data||doc.querySelectorAll('[data-preview-view]').length!==3)throw new Error('invalid metrics');
      const parsed=JSON.parse(data.textContent);if(!parsed.flow||!parsed.anomaly)throw new Error('missing metrics');
      const view=location.hash.slice(1)||'flow',selector=`[data-preview-view="${view}"]`;
      const next=doc.querySelector(selector),current=host.querySelector(selector);
      if(!next||!current)throw new Error('missing panel');
      const signature=scope+'|'+JSON.stringify(parsed[view])+'|'+next.outerHTML;
      if(signature!==applied){
        patch(current,next);
        if(view==='flow') {
          const meta=host.querySelector('.mp-live-meta'),incomingMeta=doc.querySelector('.mp-live-meta');
          if(meta&&incomingMeta)patch(meta,incomingMeta);
          else if(incomingMeta)host.insertBefore(incomingMeta.cloneNode(true),host.firstChild);
          else if(meta)meta.remove();
        }
        const stored=document.querySelector('[data-monitor-data]'),previous=JSON.parse(stored.textContent||'{}');
        previous[view]=parsed[view];stored.textContent=JSON.stringify(previous);applied=signature;
        window.dispatchEvent(new Event('monitor:updated'));
      }
      status.textContent=`${cadence()/1000}초 조회 · 변경된 값만 반영 · 마지막 조회 ${new Date().toLocaleTimeString('ko-KR',{timeZone:'Asia/Seoul',hour12:false})} KST`;
    }catch{status.textContent='자동 갱신 실패 · 이전 화면 유지 · 다음 주기에 재시도';}
    finally{clearTimeout(timeout);active=false;}
  }
  setInterval(()=>refresh(),1000);
  window.addEventListener('hashchange',()=>refresh(true));
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh(true);});
})();
