import urllib.request,re,datetime,collections,sys
ch,S,D=sys.argv[1],int(sys.argv[2]),int(sys.argv[3])
txt=''
import datetime as _dt
for d in sorted({_dt.datetime.fromtimestamp(x,_dt.timezone.utc).strftime('%Y/%-m/%-d') for x in (S,S+D)}):
    try: txt+=urllib.request.urlopen(f'https://logs.zonian.dev/channel/{ch}/{d}',timeout=90).read().decode('utf8','ignore')
    except Exception as e: print(d,e)
R=re.compile(r'\b(LUL|LULW|OMEGALUL|PepeLaugh|pepeLaugh|KEKW|KEK|ICANT|LMAO+|LMFAO|LOL|xdd|xddd|EleGiggle|pepeLaughing|LOLW|HAHA+|W+|Pog|OMG|CLIP|INSANE|HOLY|WTF|NAHH+)\b|😂|🤣|💀',re.I)
b=collections.defaultdict(set)
for l in txt.splitlines():
    m=re.match(r'\[(\S+ \S+)\] #\S+ (\S+): (.*)',l)
    if not m: continue
    t=datetime.datetime.strptime(m[1],'%Y-%m-%d %H:%M:%S').replace(tzinfo=datetime.timezone.utc).timestamp()-S
    if 0<=t<=D and R.search(m[3]): b[int(t//15)].add(m[2])
top=sorted(b.items(),key=lambda x:-len(x[1])); used=[]
for k,v in top:
    if any(abs(k-u)<8 for u in used): continue
    used.append(k); print(ch,k*15,len(v))
    if len(used)>=30: break
