"""Isolated R1/R2 lookup microbenchmarks; not an end-to-end ReasoningEngine test."""
import argparse, platform, sqlite3, statistics, time, tracemalloc

def measure(fn,n):
    for _ in range(5): fn()
    samples=[]; peak=0
    for _ in range(n):
        tracemalloc.start(); t=time.perf_counter_ns(); fn()
        samples.append((time.perf_counter_ns()-t)/1e6)
        peak=max(peak,tracemalloc.get_traced_memory()[1]); tracemalloc.stop()
    s=sorted(samples)
    return statistics.median(s),s[min(len(s)-1,int((len(s)-1)*.95+.5))],max(s),peak

def r1_fixture(nodes,fanout):
    edges=[]
    for i in range(nodes):
        for j in range(fanout): edges.append(("supports","c{}".format(i),"noise{}-{}".format(i,j),"n{}-{}".format(i,j)))
    for i in range(nodes-1): edges.append(("depends_on","c{}".format(i),"c{}".format(i+1),"d{}".format(i)))
    return edges,[["c{}".format(i) for i in range(nodes)]]

def r1_scan(edges,paths):
    out=[]
    for path in paths:
        ids=[]
        for a,b in zip(path,path[1:]):
            edge=next((e for e in edges if e[0]=="depends_on" and e[1]==a and e[2]==b),None)
            if edge is None: break
            ids.append(edge[3])
        else:
            if ids: out.append(ids)
    return out

def r1_index(edges,paths):
    index={}
    for e in edges:
        if e[0]=="depends_on": index.setdefault((e[1],e[2]),e)
    out=[]
    for path in paths:
        ids=[]
        for a,b in zip(path,path[1:]):
            edge=index.get((a,b))
            if edge is None: break
            ids.append(edge[3])
        else:
            if ids: out.append(ids)
    return out

def r2_fixture(nodes,fanout,unique):
    db=sqlite3.connect(":memory:")
    db.execute("CREATE TABLE claims(id TEXT PRIMARY KEY,payload TEXT NOT NULL)")
    db.executemany("INSERT INTO claims VALUES (?,?)",[("c{}".format(i),"present") for i in range(nodes)])
    return db,[(i,"missing{}".format(j%unique)) for i in range(nodes) for j in range(fanout)]

def r2_read(db,edges):
    out=[]
    for source,target in edges:
        row=db.execute("SELECT payload FROM claims WHERE id=?",(target,)).fetchone()
        out.append((source,row[0] if row else None))
    return out,len(edges)

def r2_cache(db,edges):
    cache={};out=[];reads=0
    for source,target in edges:
        if target not in cache:
            row=db.execute("SELECT payload FROM claims WHERE id=?",(target,)).fetchone()
            cache[target]=row[0] if row else None;reads+=1
        out.append((source,cache[target]))
    return out,reads

def main():
    p=argparse.ArgumentParser(); p.add_argument("--iterations",type=int,default=30); n=p.parse_args().iterations
    if n<2: p.error("--iterations must be >= 2")
    print("python={} sqlite={} platform={} iterations={} warmups=5".format(platform.python_version(),sqlite3.sqlite_version,platform.platform(),n))
    for name,nodes,fanout,unique in (("tiny",10,4,4),("typical",30,20,20),("dense",50,100,100),("duplicate-neighbor",50,100,5)):
        edges,paths=r1_fixture(nodes,fanout);old=r1_scan(edges,paths);new=r1_index(edges,paths);assert old==new
        db,neighbors=r2_fixture(nodes,fanout,unique);old2,reads=r2_read(db,neighbors);new2,cached=r2_cache(db,neighbors);assert old2==new2 and reads==len(neighbors) and cached==unique
        values=(measure(lambda:r1_scan(edges,paths),n),measure(lambda:r1_index(edges,paths),n),measure(lambda:r2_read(db,neighbors),n),measure(lambda:r2_cache(db,neighbors),n))
        print("[{}] R1 scan={} index={} R2 reads={} cache={} SQL {}->{}".format(name,*values,reads,cached))
        db.close()

if __name__=="__main__": main()