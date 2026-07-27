import json, sys
v99=json.load(open("dev/full40_v99_race_300.json"))
hyb=json.load(open("dev/full40_v95_hybrid_stableblob_300.json"))
v98=json.load(open("dev/full40_v98_access_layout_12m_300.json"))
TOL=1e-6
w=t=l=0; deltas=[]; infeas=[]; rows=[]
tot99=tot_h=0
for i in range(1,41):
    k=f"prob_{i}"
    r9=v99.get(k,{}); rh=hyb.get(k,{})
    o9=r9.get("obj"); oh=rh.get("obj")
    if not r9.get("feasible"): infeas.append(k)
    if o9 is None or oh is None:
        rows.append((k,o9,oh,None)); continue
    tot99+=o9; tot_h+=oh
    d=(o9-oh)/oh*100
    deltas.append(d)
    if o9 < oh-TOL: w+=1; verdict="WIN"
    elif o9 > oh+TOL: l+=1; verdict="loss"
    else: t+=1; verdict="tie"
    rows.append((k,o9,oh,d,verdict))
print(f"{'prob':>8} {'v99':>14} {'hybrid189':>14} {'%d':>8} {'verdict':>6}")
for row in sorted(rows,key=lambda x:int(x[0].split('_')[1])):
    if len(row)==5:
        k,o9,oh,d,v=row
        print(f"{k:>8} {o9:>14,.0f} {oh:>14,.0f} {d:>+7.1f}% {v:>6}")
    else:
        print(f"{row[0]:>8} obj={row[1]} hyb={row[2]}")
print(f"\nW/T/L vs hybrid189: {w}/{t}/{l}   mean %d: {sum(deltas)/len(deltas):+.2f}%   median %d: {sorted(deltas)[len(deltas)//2]:+.2f}%")
print(f"v99 total: {tot99:,.0f}   hybrid189 total: {tot_h:,.0f}   ({(tot99-tot_h)/tot_h*100:+.2f}%)")
print(f"feasible: {40-len(infeas)}/40" + (f"  INFEASIBLE: {infeas}" if infeas else ""))
