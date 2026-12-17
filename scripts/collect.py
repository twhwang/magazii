#!/usr/bin/env python3
"""공식 홈페이지를 받아 어제 기준본과 비교하고, 새로 나타난 문구를 data/auto.json 에 사실 항목으로 기록한다.
비밀키 없음. 가격·할인 관련 줄은 기록하지 않는다."""
import json, re, html, hashlib, subprocess, datetime, sys, pathlib
from html.parser import HTMLParser
ROOT = pathlib.Path(__file__).resolve().parent.parent
BOARDS = sorted((ROOT/'data/boards').glob('*/board.json'))
class P(HTMLParser):
    def __init__(s): super().__init__(); s.k=0; s.o=[]
    def handle_starttag(s,t,a):
        if t in('script','style','noscript','svg'): s.k+=1
        if t in('p','div','li','br','h1','h2','h3','h4','tr','a','section'): s.o.append('\n')
    def handle_endtag(s,t):
        if t in('script','style','noscript','svg') and s.k: s.k-=1
    def handle_data(s,d):
        if not s.k: s.o.append(d)
def norm(raw):
    p=P(); p.feed(raw); seen=[]; st=set()
    for l in ''.join(p.o).split('\n'):
        l=re.sub(r'\s+',' ',html.unescape(l)).strip()
        if len(l)>=4 and l not in st: st.add(l); seen.append(l)
    return seen
def fetch(u):
    for _ in range(3):
        r=subprocess.run(['curl','-sL','--http1.1','--max-time','40','-A','Mozilla/5.0','-w','\n%{http_code}',u],capture_output=True)
        if r.returncode==0:
            body,_,code=r.stdout.decode('utf-8','ignore').rpartition('\n')
            if code=='200' and len(body)>2000: return body
    return None
NOISE=re.compile(r'(^[\d,:.\s]+(명|건|개)?$|님이|예약했어요|실시간|방문자|누적|현재 \d|\d{1,2}:\d{2}|\d[\d,]*\s*(원|만원|%)|할인|특가|최저가|증정|쿠폰|혜택가|\d+\s*샷|\d+\s*회|1\+1|이벤트가|\d+\.\d+\s*~|오늘 .*진료시간은|저작권|COPYRIGHT|사업자|전화|상담하기|맨위로|개인정보)',re.I)
today=datetime.date.today().isoformat()
total=0
for bj in BOARDS:
    B=bj.parent; board=json.loads(bj.read_text(encoding='utf-8')); sites=board.get('sites',{})
    ST=B/'snap/state.json'; AUTO=B/'auto.json'
    state=json.loads(ST.read_text(encoding='utf-8')) if ST.exists() else {'date':'','sites':{}}
    auto=json.loads(AUTO.read_text(encoding='utf-8')) if AUTO.exists() else []
    new=[]
    for dom,meta in sites.items():
        body=fetch(meta['url'])
        if not body: print('skip',board['id'],dom); continue
        L=norm(body); v=state['sites'].setdefault(dom,{'who':meta['who'],'lines':[],'n':0,'sha':''})
        first=not v['lines']
        old=set(v['lines']); cur=set(L)
        added=[l for l in L if l not in old and len(l)<=80 and not NOISE.search(l)][:6]
        removed=[l for l in v['lines'] if l not in cur and len(l)<=80 and not NOISE.search(l)][:6]
        if (added or removed) and not first:
            parts=[]
            if added: parts.append('새로 나타난 문구: '+' / '.join('‘%s’'%x for x in added))
            if removed: parts.append('사라진 문구: '+' / '.join('‘%s’'%x for x in removed))
            new.append({"id":"auto%s-%s"%(today.replace('-',''),dom.split('.')[0]),"date":today,"tag":"경쟁 변화","who":meta['who'],"title":"%s 공식 홈페이지 문구 변화 감지"%meta['who'],"body":' · '.join(parts)+'. 원문 비교만 한 자동 기록이며, 의미 해석은 하지 않았습니다.',"src":"병원 공식 홈페이지","obs":"%s 자동 관측"%today[5:].replace('-','/'),"kind":"사실","pick":"공식 홈페이지의 변화는 경쟁 의원이 무엇을 앞세우는지 보여 주는 신호라서 올렸습니다."})
        v['who']=meta['who']; v['lines']=L[:1500]; v['n']=len(L); v['sha']=hashlib.sha256('\n'.join(L).encode()).hexdigest()[:16]
    state['date']=today
    ST.parent.mkdir(parents=True,exist_ok=True)
    ST.write_text(json.dumps(state,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    ids={a['id'] for a in auto}
    auto=[n for n in new if n['id'] not in ids]+auto
    AUTO.write_text(json.dumps(auto[:40],ensure_ascii=False,indent=1),encoding='utf-8')
    total+=len(new); print(board['id'],'new items',len(new))
print('total',total)
