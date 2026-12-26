"""Compare Python/Node duplicate-member preflight cost on wide JSON objects."""
from __future__ import annotations
import argparse
import json
import shutil
import statistics
import subprocess
import time
import tracemalloc
from pathlib import Path
from typing import Any

ROOT=Path(__file__).resolve().parents[1]
NODE=ROOT/"scripts"/"probe_json_preflight_wide_object_cost.mjs"
MAX_BYTES=1_048_576

def reject_pairs(pairs: list[tuple[str,Any]]) -> dict[str,Any]:
    result={}
    for key,value in pairs:
        if key in result: raise ValueError("duplicate member")
        result[key]=value
    return result

def parse_python(raw: str) -> Any:
    if len(raw.encode("utf-8",errors="strict"))>MAX_BYTES: raise ValueError("input limit")
    return json.loads(raw,object_pairs_hook=reject_pairs,
        parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))

def build_raw(size: int, mode: str) -> str:
    if type(size) is not int or not 1<=size<=40000: raise ValueError("size outside 1..40000")
    if mode not in {"unique","duplicate-first","duplicate-last"}: raise ValueError("invalid mode")
    pairs=[(f"k{n}",n) for n in range(size)]
    if mode=="duplicate-first": pairs.insert(1,("k0",-1))
    if mode=="duplicate-last": pairs.append(("k0",-1))
    raw="{"+",".join(json.dumps(k)+":"+str(v) for k,v in pairs)+"}"
    if len(raw.encode("utf-8"))>MAX_BYTES: raise ValueError("generated input exceeds 1 MiB")
    return raw

def p95(values):
    ordered=sorted(values)
    return ordered[max(0,min(len(ordered)-1,int(0.95*len(ordered)+0.999)-1))]

def measure_python(raw: str,repeats: int):
    times=[];peaks=[];expected='"k0":-1' not in raw
    for _ in range(repeats):
        tracemalloc.start();start=time.perf_counter()
        try: parse_python(raw);accepted=True
        except ValueError: accepted=False
        times.append((time.perf_counter()-start)*1000)
        _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
        if accepted is not expected: raise AssertionError("Python acceptance mismatch")
        peaks.append(peak)
    return {"p50_ms":round(statistics.median(times),4),"p95_ms":round(p95(times),4),
            "peak_tracemalloc_bytes":int(statistics.median(peaks))}

def measure_node(raw: str,repeats: int):
    node=shutil.which("node")
    if not node: raise RuntimeError("Node.js is required")
    wall=[];scan=[];rss=[];expected='"k0":-1' not in raw
    for _ in range(repeats):
        start=time.perf_counter()
        result=subprocess.run([node,str(NODE)],input=raw,capture_output=True,text=True,
            encoding="utf-8",check=True,timeout=30)
        wall.append((time.perf_counter()-start)*1000)
        data=json.loads(result.stdout)
        if data["accepted"] is not expected: raise AssertionError("Node acceptance mismatch")
        scan.append(float(data["elapsed_ms"]));rss.append(int(data["rss_bytes"]))
    return {"process_p50_ms":round(statistics.median(wall),4),
            "process_p95_ms":round(p95(wall),4),"scanner_p50_ms":round(statistics.median(scan),4),
            "rss_bytes":int(statistics.median(rss))}

def run_benchmark(sizes: list[int],repeats: int=3):
    if type(repeats) is not int or not 1<=repeats<=9: raise ValueError("repeats outside 1..9")
    rows=[]
    for size in sizes:
        for mode in ("unique","duplicate-first","duplicate-last"):
            raw=build_raw(size,mode)
            rows.append({"members":size,"mode":mode,"input_bytes":len(raw.encode("utf-8")),
                "repeats":repeats,"python":measure_python(raw,repeats),"node":measure_node(raw,repeats)})
    return {"benchmark":"wide-object duplicate-member preflight","max_input_bytes":MAX_BYTES,
        "rows":rows,"limitations":["flat synthetic objects only",
        "Node RSS includes process startup and is not incremental peak allocation",
        "Python tracemalloc excludes native/interpreter allocations",
        "Node wall time includes process startup; Python timing is in-process",
        "no transport, concurrency, database, or endpoint workload is modeled"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sizes",nargs="+",type=int,default=[100,1000,10000,25000])
    parser.add_argument("--repeats",type=int,default=3)
    args=parser.parse_args()
    if any(n<1 or n>40000 for n in args.sizes): parser.error("--sizes must be in 1..40000")
    print(json.dumps(run_benchmark(args.sizes,args.repeats),sort_keys=True))

if __name__=="__main__": main()
