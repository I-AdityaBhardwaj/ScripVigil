/* Private Upstox quote layer. Never mutate the demo stock dataset or historical analysis. */
(() => {
  const config = window.SCRIPTVIGIL_CONFIG;
  const enabled = Boolean(config?.upstoxEnabled);
  // Candidate keys from the bundled NSE directory; provider must confirm the key.
  const isins = {RELIANCE:'INE002A01018',TCS:'INE467B01029',INFY:'INE009A01021',HDFCBANK:'INE040A01034',ICICIBANK:'INE090A01021',SUNPHARMA:'INE044A01036',MARUTI:'INE585B01010',TATASTEEL:'INE081A01020',ITC:'INE154A01025'};
  const indices = ["NSE_INDEX|Nifty 50", "BSE_INDEX|SENSEX", "NSE_INDEX|Nifty Bank", "NSE_INDEX|Nifty IT", "NSE_INDEX|Nifty Next 50", "NSE_INDEX|Nifty 100", "NSE_INDEX|Nifty 500", "NSE_INDEX|Nifty Midcap 100", "NSE_INDEX|Nifty Auto", "NSE_INDEX|Nifty Pharma", "NSE_INDEX|Nifty FMCG", "NSE_INDEX|India VIX"];
  const cache = new Map(), pending = new Map();
  let master = null;
  if(enabled) fetch(`${config.apiBaseUrl}/instruments/master`).then(r=>r.ok?r.json():null).then(d=>{if(d?.records){master=d.records;refresh(true);}}).catch(()=>{});
  const interval = config?.quoteRefreshInterval || 30000;
  const fmt = (v, currency=false) => Number.isFinite(v) ? (currency?'₹':'') + v.toLocaleString('en-IN',{minimumFractionDigits:currency?2:0,maximumFractionDigits:2}) : '—';
  const number = v => typeof v === 'number' && Number.isFinite(v) ? v : null;
  const equityKey = item => {
    const exchange = String(item.exchange || '').toUpperCase();
    const isin = String(item.isin || (exchange==='NSE' ? isins[item.symbol] || '' : '')).toUpperCase();
    if(master){const matches=master.filter(r=>r.exchange===exchange && (isin?r.isin===isin:r.trading_symbol===item.symbol));return matches.length===1?matches[0].instrument_key:null;}
    return ['NSE','BSE'].includes(exchange) && /^[A-Z0-9]{12}$/.test(isin) ? `${exchange}_EQ|${isin}` : null;
  };
  const stamp = v => {
    if (v == null || v === '' || v === 0 || v === '0') return 'Unavailable';
    const d = new Date(/^\d+$/.test(String(v)) ? Number(v) : v);
    return Number.isFinite(d.getTime()) ? d.toLocaleString('en-IN',{timeZone:'Asia/Kolkata',dateStyle:'medium',timeStyle:'medium'})+' IST' : 'Unavailable';
  };
  function normalize(raw) {
    const price=number(raw?.last_price), change=number(raw?.net_change);
    if (price===null || price<=0) throw new Error('No valid last price returned');
    const previous=change===null ? null : price-change;
    return {price,change,percent:previous>0?change/previous*100:null,previous:previous>0?previous:null,open:number(raw.ohlc?.open),high:number(raw.ohlc?.high),low:number(raw.ohlc?.low),volume:number(raw.volume),trade:stamp(raw.last_trade_time),feed:stamp(raw.timestamp)};
  }
  const signed = v => v===null || !Number.isFinite(v) ? '—' : `${v>=0?'+':''}${v.toFixed(2)}%`;
  const put = (el,text) => {if(el) el.textContent=text;};
  function changeText(el,q) {if(!el)return; put(el,q?signed(q.percent):'Unavailable');el.classList.toggle('up',q?.percent>=0 && q?.percent!=null);el.classList.toggle('down',q?.percent<0);}
  function entry(key) {return cache.get(key);}
  function status(e) {return e?.quote ? (e.error?'Last quote · refresh failed':Date.now()-e.fetched>interval*2?'Last quote · refresh overdue':'Last available quote') : (e?.error?'Unavailable':'Loading quote…');}
  function paint() {
    document.querySelectorAll('[data-upstox-panel]').forEach(el=>{
      const key=el.dataset.upstoxPanel,e=entry(key),q=e?.quote;
      put(el.querySelector('[data-q-status]'),!key?'No valid exchange/ISIN mapping':status(e));
      put(el.querySelector('[data-q-error]'),e?.error || '');
      put(el.querySelector('[data-q-price]'),fmt(q?.price,true));
      changeText(el.querySelector('[data-q-change]'),q);
      for(const f of ['open','high','low','previous','volume'])put(el.querySelector(`[data-q-field="${f}"]`),fmt(q?.[f],f!=='volume'));
      for(const f of ['trade','feed'])put(el.querySelector(`[data-q-field="${f}"]`),q?.[f]||'—');
      put(el.querySelector('[data-q-field="received"]'),e?.fetched?stamp(e.fetched):'—');
    });
    document.querySelectorAll('[data-quote-symbol]').forEach(el=>{
      const e=entry(equityKey({symbol:el.dataset.quoteSymbol,exchange:'NSE'})),q=e?.quote;
      put(el.querySelector('strong'),fmt(q?.price,true));changeText(el.querySelector('span,small'),q);if(q && (e.error || Date.now()-e.fetched>interval*2)) el.querySelector('span,small').textContent += ' · stale';el.title=status(e)+(q?' · '+q.trade:'');
    });
    for(const f of ['price','change'])document.querySelectorAll(`[data-quote-${f}]`).forEach(el=>{
      const e=entry(equityKey({symbol:el.dataset[f==='price'?'quotePrice':'quoteChange'],exchange:'NSE'}));
      if(f==='price')put(el,fmt(e?.quote?.price,true));else {changeText(el,e?.quote);if(e?.quote && (e.error || Date.now()-e.fetched>interval*2))el.textContent += ' · stale';}el.title=status(e);
    });
    const ribbon=document.querySelectorAll('.market-ribbon .ribbon-quote');
    ribbon.forEach(el=>{const key=el.dataset.indexKey,e=entry(key);put(el.querySelector('b'),fmt(e?.quote?.price));changeText(el.querySelector('em'),e?.quote);if(e?.quote && (e.error || Date.now()-e.fetched>interval*2))el.querySelector('em').textContent += ' · stale';el.title=status(e)+(e?.quote?' · Feed '+e.quote.feed:'');});
    const all=[...cache.values()];
    put(document.querySelector('.ribbon-update'),indices.some(k=>entry(k)?.error)?'Upstox · some index quotes unavailable/stale':'Upstox · last available · 30s');
    put(document.getElementById('quoteWatchlistStatus'),all.some(e=>e.error)?'Upstox · some quotes unavailable/stale':'Upstox · last available quotes');
  }
  async function batch(keys) {
    if(master){const invalid=keys.filter(k=>k.includes("_EQ|")&&!master.some(r=>r.instrument_key===k));for(const key of invalid)cache.set(key,{error:"Not found in synchronized instrument master",attempt:Date.now()});keys=keys.filter(k=>!invalid.includes(k));if(!keys.length)return;}
    const url=new URL(`${config.apiBaseUrl}/market/quote`);url.searchParams.set('instrument_key',keys.join(','));
    const response=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(20000)});
    const body=await response.json();
    if(!response.ok || body.result?.status!=='success')throw new Error(typeof body.detail==='string'?body.detail:`Quote request failed (${response.status})`);
    const data=body.result.data || {};
    for(const key of keys){
      const raw=Object.values(data).find(v=>v?.instrument_token===key) || (key.includes('_INDEX|') ? data[key.replace('|',':')] : null);
      try {cache.set(key,{quote:normalize(raw),fetched:Date.now(),attempt:Date.now()});}
      catch(error){cache.set(key,{...cache.get(key),error:error.message,attempt:Date.now()});}
    }
  }
  async function load(keys,force) {
    keys=[...new Set(keys.filter(Boolean))].filter(k=>!pending.has(k)&&(force||Date.now()-(entry(k)?.attempt||0)>=interval));
    if(!keys.length)return;
    keys.forEach(k=>pending.set(k,true));
    try{await batch(keys);}catch(error){
      // An unsupported candidate can reject an entire batch. Isolate it without fabricating prices.
      if(keys.length>1 && /HTTP 400|HTTP 404/.test(error.message)){
        for(const key of keys)try{await batch([key]);}catch(e){cache.set(key,{...entry(key),error:e.message,attempt:Date.now()});}
      }else keys.forEach(k=>cache.set(k,{...entry(k),error:error.message,attempt:Date.now()}));
    }finally{keys.forEach(k=>pending.delete(k));paint();}
  }
  function refresh(force=false) {
    if(!enabled || document.visibilityState==='hidden')return;
    paint();
    const symbols=[...document.querySelectorAll('[data-quote-symbol],[data-quote-price]')].map(el=>el.dataset.quoteSymbol||el.dataset.quotePrice);
    const keys=symbols.map(symbol=>equityKey({symbol,exchange:'NSE'}));
    const selected=[...document.querySelectorAll('[data-upstox-panel]')].map(el=>el.dataset.upstoxPanel);
    load(indices,force);load(keys,force);load(selected,force);
  }
  function panel(item) {
    if(!enabled)return '';
    const key=equityKey(item)||'';
    return `<section class="card pad upstox-panel" data-upstox-panel="${key}" style="margin-bottom:15px"><div class="card-title"><div><h3>Upstox market quote</h3><small>Private analytics · last available exchange quote · refresh every 30 seconds</small></div><button type="button" class="btn" data-upstox-refresh>↻ Refresh quote</button></div><div class="price-big" data-q-price>—</div><div data-q-change>—</div><p class="subtitle" data-q-status>Loading quote…</p><div class="stats-6" style="margin-top:12px">${[['Open','open'],['Day high','high'],['Day low','low'],['Previous close (derived)','previous'],['Volume','volume'],['Last trade','trade'],['Provider timestamp','feed'],['Retrieved at','received']].map(([label,f])=>`<div class="stat-box"><span>${label}</span><strong data-q-field="${f}">—</strong></div>`).join('')}</div><p class="subtitle" data-q-error></p><p class="subtitle">A current retrieval timestamp does not establish a current trade. Historical analysis below uses a separate historical provider.</p></section>`;
  }
  // The duplicate group is visual only and receives the same quotes by key.
  const track = document.querySelector('.ribbon-track');
  const toggle = document.querySelector('.ribbon-toggle');
  if(track && toggle){
    const group = track.querySelector('.ribbon-group');
    const copy = group.cloneNode(true);
    copy.setAttribute('aria-hidden','true');
    track.appendChild(copy);
    const viewport=track.parentElement;
    const reduced=window.matchMedia('(prefers-reduced-motion: reduce)');
    let paused=reduced.matches;
    const setPaused=value=>{paused=value;viewport.classList.toggle('ribbon-paused',paused);toggle.textContent=paused?'Play':'Pause';toggle.setAttribute('aria-pressed',String(paused));toggle.setAttribute('aria-label',paused?'Play scrolling market ticker':'Pause scrolling market ticker');if(!paused)viewport.scrollLeft=0;};
    setPaused(paused);
    toggle.addEventListener('click',()=>setPaused(!paused));
    reduced.addEventListener?.('change',e=>setPaused(e.matches));
  }
  window.ScripVigilQuotes={panel,refresh,equityKey};
  if(enabled){
    document.querySelector('.market-ribbon')?.setAttribute('aria-label','Upstox market index quotes');
    put(document.querySelector('.market-ribbon-label b'),'· UPSTOX');
    document.querySelectorAll('.ribbon-quote b,.ribbon-quote em').forEach(el=>put(el,'—'));
    document.addEventListener('click',e=>{if(e.target.closest('[data-upstox-refresh]'))refresh(true);});
    document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')refresh();});
    window.setInterval(refresh,interval);
  }
})();
