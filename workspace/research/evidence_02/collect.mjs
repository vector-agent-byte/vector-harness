import fs from 'node:fs';
const dir='research/evidence_02/';
const sources=[
['spider2','https://spider2-sql.github.io/'],
['bird','https://bird-bench.github.io/'],
['bird_interact','https://bird-interact.github.io/'],
['powerbi','https://learn.microsoft.com/en-us/power-bi/create-reports/copilot-introduction'],
['powerbi_prepare','https://learn.microsoft.com/en-us/power-bi/create-reports/copilot-prepare-data-ai'],
['snowflake','https://docs.snowflake.com/en/user-guide/snowflake-cortex/cortex-analyst'],
['databricks','https://docs.databricks.com/en/genie/index.html'],
['datalore','https://www.jetbrains.com/help/datalore/datalore-ai.html'],
['lida','https://arxiv.org/abs/2303.02927']];
const queries=['site:spider2-sql.github.io Spider 2.0 2025 632','site:bird-interact.github.io 2025 benchmark','site:learn.microsoft.com power bi copilot semantic model 2025','site:arxiv.org 2025 exploratory data analysis visualization benchmark LLM'];
const jobs=[...sources,...queries.map((q,i)=>['search_'+(i+1),'https://www.google.com/search?q='+encodeURIComponent(q)])];
const log=await Promise.all(jobs.map(async([id,url])=>{let date=new Date().toISOString();try{let r=await fetch(url,{signal:AbortSignal.timeout(45000)});let html=await r.text();fs.writeFileSync(dir+id+'.html',html);let text=html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi,'').replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi,'').replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;/g,' ').replace(/&amp;/g,'&').replace(/\s+/g,' ');fs.writeFileSync(dir+id+'.txt',text);return{id,url,finalURL:r.url,status:r.status,date,length:html.length};}catch(e){return{id,url,date,error:String(e)}}}));
fs.writeFileSync(dir+'manifest.json',JSON.stringify({retrievedAt:new Date().toISOString(),queries,attempts:[{method:'z-ai CLI',result:'not recognized'},{method:'SDK import',result:"Cannot find package z-ai-web-dev-sdk"}],fallback:'Public Google search and direct official HTTP fetch; status does not imply usable search results.',sources:log},null,2));console.log(JSON.stringify(log,null,2));
