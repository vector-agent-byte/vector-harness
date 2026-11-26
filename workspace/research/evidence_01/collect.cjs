const fs=require('fs');
const path=require('path');
const dir=__dirname;
const queries=['2025 2026 LLM data preparation data acquisition cleaning entity matching survey','site.arxiv.org 2025 DocETL semantic data processing','site.nist.gov generative AI profile 600-1 data governance'];
async function main(){
const Z=require('z-ai-web-dev-sdk').default;
let log={time:new Date().toISOString(),localTime:new Date().toString(),queries,skill:'web-search',attempts:[]};
try{const z=await Z.create();for(const query of queries){const result=await z.functions.invoke('web_search',{query,num:6});log.attempts.push({query,result});}}catch(e){log.error=e.message;}
fs.writeFileSync(path.join(dir,'web_search_raw.json'),JSON.stringify(log,null,2));
const urls=[['bing','https://www.bing.com/search?q='+encodeURIComponent(queries[0])],['arxiv_docetl','https://arxiv.org/abs/2410.12189'],['openai_structured','https://openai.com/index/introducing-structured-outputs-in-the-api/'],['nist','https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence']];
await Promise.all(urls.map(async([id,url])=>{let meta={url,time:new Date().toISOString()};try{let r=await fetch(url,{signal:AbortSignal.timeout(25000)});meta.status=r.status;let text=await r.text();fs.writeFileSync(path.join(dir,id+'.html'),text);meta.bytes=Buffer.byteLength(text);}catch(e){meta.error=e.message;}fs.writeFileSync(path.join(dir,id+'.json'),JSON.stringify(meta,null,2));console.log(id,meta);}));
}
main();