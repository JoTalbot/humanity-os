#!/usr/bin/env node
import { performance } from "node:perf_hooks";
const MAX_BYTES=1048576;
function scan(s) {
 let i=0;
 const ws=()=>{while (/[\t\n\r ]/.test(s[i]??"")) i++;};
 const fail=m=>{throw new SyntaxError(m);};
 function str() {
  const start=i;
  if(s[i]!=='"') fail("expected string");
  i++;
  while(i<s.length) {
   if(s[i]==='"'){i++;return JSON.parse(s.slice(start,i));}
   if(s[i]==="\\"){i+=2;continue;}
   if(s.charCodeAt(i)<32) fail("control");
   i++;
  }
  fail("unterminated string");
 }
 function val(depth=0) {
  if(depth>128) fail("depth");
  ws(); const c=s[i];
  if(c==="{") {
   i++;ws();const keys=new Set();
   if(s[i]==="}"){i++;return;}
   while(true) {
    ws();const k=str();if(keys.has(k)) fail("duplicate");keys.add(k);
    ws();if(s[i++]!==":")fail("colon");val(depth+1);ws();
    if(s[i]==="}"){i++;return;}if(s[i++]!==",")fail("comma");
   }
  }
  if(c==="[") {
   i++;ws();if(s[i]==="]"){i++;return;}
   while(true){val(depth+1);ws();if(s[i]==="]"){i++;return;}if(s[i++]!==",")fail("comma");}
  }
  if(c==='"'){str();return;}
  const rest=s.slice(i), lit=/^(true|false|null)/.exec(rest);
  if(lit){i+=lit[0].length;return;}
  const num=/^-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?/.exec(rest);
  if(num){i+=num[0].length;return;}fail("value");
 }
 val(1);ws();if(i!==s.length)fail("trailing");
}
const chunks=[];let bytes=0;
for await(const chunk of process.stdin){bytes+=chunk.length;if(bytes>MAX_BYTES)throw new RangeError("input limit");chunks.push(chunk);}
const start=performance.now();let accepted=false,error=null;
try{const raw=new TextDecoder("utf-8",{fatal:true,ignoreBOM:true}).decode(Buffer.concat(chunks,bytes));scan(raw);JSON.parse(raw);accepted=true;}
catch(e){error=e.name??"Error";}
const mem=process.memoryUsage();
process.stdout.write(JSON.stringify({accepted,error,input_bytes:bytes,elapsed_ms:performance.now()-start,rss_bytes:mem.rss,heap_used_bytes:mem.heapUsed}));
