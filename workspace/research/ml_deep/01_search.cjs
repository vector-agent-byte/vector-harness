const fs=require('fs');
const queries=[
'TabPFN 2025 Nature accurate predictions small tabular datasets',
'2025 tabular deep learning TabM ICLR paper',
'2026 tabular foundation models benchmark generalization paper',
'2025 2026 causal out of distribution generalization survey machine learning',
'2025 statistical learning generalization PAC Bayes survey',
'In search of lost domain generalization ICLR 2021',
'2026 causal invariant prediction out of distribution generalization arxiv'
];
const clean=s=>s.replace(/<script[\s\S]*?<\/script>/gi,'').replace(/<style[\s\S]*?<\/style>/gi,'').replace(/<[^>]+>/g,' ').replace(/&nbsp;|&#160;/g,' ').replace(/&amp;/g,'&').replace(/\s+/g,' ').trim();
(async()=>{let out={research_date:'2026-11-19 (user supplied)',clock:new Date().toISOString(),method:'Bing HTML via Node fetch; SDK module and CLI absent; Google curl connection failed',searches:[]};for(let i=0;i<queries.length;i++){let q=queries[i],url='https://www.bing.com/search?q='+encodeURIComponent(q);try{let r=await fetch(url,{signal:AbortSignal.timeout(45000)}),html=await r.text();let blocks=html.match(/<li class="b_algo"[\s\S]*?<\/li>/g)||[];out.searches.push({id:i+1,query:q,url,status:r.status,html,extracted:blocks.map(clean)});console.log('\nQUERY '+(i+1)+' '+q+'\n'+(blocks.length?blocks.map(clean).join('\n'):clean(html).slice(0,13000)));}catch(e){out.searches.push({query:q,error:e.message});}fs.writeFileSync('research/ml_deep/01_search_raw.json',JSON.stringify(out,null,2));}})();