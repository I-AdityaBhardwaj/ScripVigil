// Node built-in test runner: node --test tests/quotes.test.cjs
const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');
const source=fs.readFileSync(require('node:path').join(__dirname,'../quotes.js'),'utf8');
function harness(){
 const fields=new Map();const element=()=>({textContent:'',title:'',classList:{toggle(){}},setAttribute(){}});
 const panel={dataset:{upstoxPanel:'NSE_EQ|INE467B01029'},querySelector(s){if(!fields.has(s))fields.set(s,element());return fields.get(s);}};
 let failed=false,calls=0;
 const document={visibilityState:'visible',querySelector:()=>null,getElementById:()=>null,querySelectorAll:s=>s==='[data-upstox-panel]'?[panel]:[],addEventListener(){}};
 const window={SCRIPTVIGIL_CONFIG:{upstoxEnabled:true,apiBaseUrl:'http://127.0.0.1:8002/api'},setInterval(){}};
 const fetch=async url=>{calls++; const keys=new URL(url).searchParams.get('instrument_key').split(',');return {ok:!failed,status:failed?502:200,json:async()=>failed?{detail:'Upstox rejected the token'}:{result:{status:'success',data:keys.includes(panel.dataset.upstoxPanel)?{'NSE_EQ:TCS':{instrument_token:panel.dataset.upstoxPanel,last_price:2546,net_change:46,ohlc:{close:2546,open:2520,high:2562.7,low:2519.9},volume:3788761,last_trade_time:'1796380164160',timestamp:'2026-12-05T17:11:33.071+05:30'}}:{}}}}};
 vm.runInNewContext(source,{window,document,fetch,URL,AbortSignal,Date,Map,Set,Number,Object,String,Boolean,Array,Error});
 return {window,fields,panel,fail:()=>failed=true,calls:()=>calls};
}
const flush=()=>new Promise(r=>setImmediate(r));
test('selected quote uses net change, not OHLC close; stale quote on failure',async()=>{const h=harness(); h.window.ScripVigilQuotes.refresh();await flush();assert.equal(h.fields.get('[data-q-price]').textContent,'₹2,546.00');assert.equal(h.fields.get('[data-q-change]').textContent,'+1.84%');assert.equal(h.fields.get('[data-q-field="previous"]').textContent,'₹2,500.00');assert.match(h.fields.get('[data-q-field="trade"]').textContent,/IST/);h.fail();h.window.ScripVigilQuotes.refresh(true);await flush();assert.match(h.fields.get('[data-q-status]').textContent,/refresh failed/);assert.equal(h.fields.get('[data-q-price]').textContent,'₹2,546.00');});
test('invalid candidate gets no quote panel key',()=>{const h=harness();assert.match(h.window.ScripVigilQuotes.panel({symbol:'ABC',exchange:'NSE'}),/data-upstox-panel=""/);});
