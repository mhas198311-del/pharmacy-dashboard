"""Name matching between warehouse lists and our items (ported from the old Subagents whmatch.py)."""
# flake8: noqa
import re, unicodedata, difflib, collections
UNIT={'GM':'G','GR':'G','GRM':'G','GMS':'G','GRAM':'G','MLS':'ML','TABS':'TAB','TABLET':'TAB','TABLETS':'TAB','CAPS':'CAP','CAPSULE':'CAP','CAPSULES':'CAP',
      'CAPLET':'TAB','CAPLETS':'TAB','SYP':'SYR','SYRUP':'SYR','SUSPENSION':'SUSP','AMPOULE':'AMP','AMPOULES':'AMP','AMPS':'AMP','INJECTION':'INJ',
      'OINTMENT':'OINT','DROPS':'DROP','EYE':'E','E/D':'ED','SACHETS':'SACH','SACHET':'SACH','SUPP':'SUPP','SUPPOSITORIES':'SUPP','VIALS':'VIAL','CR':'CREAM'}
NOISE={'S','THE','OF','AND','WITH','FOR','FD','OFFER','NEW','PCS','PC','X'}
def norm(s):
    s=unicodedata.normalize('NFKC',str(s)).upper()
    s=re.sub(r"[`'’]S\b",' ',s)
    s=re.sub(r'(\d),(\d{3})',r'\1\2',s)
    s=re.sub(r'(?<=\d)(?=[A-Z])|(?<=[A-Z])(?=\d)',' ',s)
    s=re.sub(r'[^A-Z0-9.؀-ۿ]+',' ',s)
    toks=[]
    for t in s.split():
        t=t.strip('.')
        if not t: continue
        t=UNIT.get(t,t)
        if t in NOISE: continue
        toks.append(t)
    return toks
def nums(toks): return [t for t in toks if re.fullmatch(r'\d+(\.\d+)?',t)]
def words(toks): return [t for t in toks if not re.fullmatch(r'\d+(\.\d+)?',t)]
class Index:
    def __init__(self,recs):
        self.recs=recs; self.by=collections.defaultdict(list)
        for i,r in enumerate(recs):
            r['_t']=norm(r['name']); w=words(r['_t'])
            for t in set(w[:3]):
                if len(t)>=3: self.by[(r['wh'],t[:4])].append(i)
    def cands(self,wh,toks):
        w=words(toks); s=set()
        for t in w[:2]:
            if len(t)>=3: s.update(self.by.get((wh,t[:4]),[]))
        return s
def score(a,b):
    wa,wb=words(a),words(b)
    if not wa or not wb: return 0
    first = 1.0 if wa[0]==wb[0] else (0.6 if difflib.SequenceMatcher(None,wa[0],wb[0]).ratio()>=0.8 else 0)
    if first==0: return 0
    sa,sb=set(wa),set(wb)
    jw=len(sa&sb)/len(sa|sb)
    na,nb=nums(a),nums(b)
    if na and nb:
        fa=[float(x) for x in na]; fb=[float(x) for x in nb]
        common=len(set(fa)&set(fb))
        numsc= 1.0 if common==len(set(fa)) else (0.5 if common else -0.6)
    elif na or nb: numsc=0.0
    else: numsc=0.5
    r=difflib.SequenceMatcher(None,' '.join(a),' '.join(b)).ratio()
    return round(0.35*first+0.3*jw+0.2*numsc+0.25*r,3)
def best(idx,wh,name,n=3):
    t=norm(name); out=[]
    for i in idx.cands(wh,t):
        sc=score(t,idx.recs[i]['_t'])
        if sc>0: out.append((sc,i))
    out.sort(reverse=True)
    return out[:n]
GENERIC={'TAB','CAP','ML','G','MG','CREAM','SYR','SUSP','DROP','ED','E','AMP','INJ','OINT','GEL','SPRAY','LOTION','SACH','VIAL','MCG','IU','SOLUTION','SOL','OD','ODT','N'}
def coverage(a,b):
    wa=[t for t in words(a) if t not in GENERIC and len(t)>1]
    wb=[t for t in words(b) if len(t)>1]
    if not wa: return 1.0
    hit=0
    for t in wa:
        if t in wb or any(difflib.SequenceMatcher(None,t,u).ratio()>=0.85 or (len(t)>=4 and (u.startswith(t) or t.startswith(u)) and len(u)>=4) for u in wb): hit+=1
    return hit/len(wa)
def best2(idx,wh,name,n=1):
    t=norm(name); out=[]
    for i in idx.cands(wh,t):
        bt=idx.recs[i]['_t']; sc=score(t,bt)
        if sc<=0: continue
        cv=coverage(t,bt)
        out.append((round(sc*0.6+cv*0.4,3),i,cv))
    out.sort(reverse=True)
    return out[:n]
SU={'MG','ML','G','MCG','IU','L','KG','M','CM','MM'}
def strengths(t):
    out=set()
    for i,x in enumerate(t[:-1]):
        if re.fullmatch(r'\d+(\.\d+)?',x) and t[i+1] in SU: out.add((float(x),t[i+1]))
    return out
def plain_nums(t):
    out=[float(x) for x in nums(t)]
    for i,x in enumerate(t[:-1]):
        if re.fullmatch(r'\d+(\.\d+)?',x) and t[i+1] in SU and float(x) in out: out.remove(float(x))
    return set(out)
def check(a,b):
    sa,sb=strengths(a),strengths(b)
    if sa and sb and not (sa<=sb or sb<=sa): return 'reject'
    pa,pb=plain_nums(a),plain_nums(b)
    if (sa and not sb) or (sb and not sa): return 'review'
    if pa and pb and not (pa&pb): return 'review'
    if pa and not pb: return 'review'
    return 'ok'
