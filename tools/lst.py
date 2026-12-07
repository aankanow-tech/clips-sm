import yt_dlp,json,time,sys
from concurrent.futures import ThreadPoolExecutor
H=float(sys.argv[1]); chs=sys.argv[2:]
ents=[]
def flat(ch):
    with yt_dlp.YoutubeDL({'quiet':True,'extract_flat':True,'playlistend':80,'ignoreerrors':True}) as y:
        return [(ch,e['url']) for e in (y.extract_info(f'https://www.twitch.tv/{ch}/clips?filter=clips&range='+('24hr' if H<=24 else '7d' if H<=168 else '30d')+'',download=False) or {}).get('entries') or [] if e]
with ThreadPoolExecutor(8) as ex: [ents.extend(x) for x in ex.map(flat,chs)]
def full(a):
    ch,u=a
    with yt_dlp.YoutubeDL({'quiet':True,'ignoreerrors':True}) as y:
        try: i=y.extract_info(u,download=False); return dict(ch=ch,id=str(i['id']),url=i['webpage_url'],title=i.get('title'),views=i.get('view_count') or 0,dur=i.get('duration'),ts=i.get('timestamp'),cat=(i.get('categories') or [''])[0])
        except: return None
with ThreadPoolExecutor(16) as ex: out=[r for r in ex.map(full,ents) if r]
now=time.time(); out=[x for x in out if x['ts'] and now-x['ts']<H*3600]
out=list({x['id']:x for x in out}.values()); out.sort(key=lambda x:-x['views']); json.dump(out,open('list.json','w'))
for x in out[:60]: print(x['views'],x['ch'],x['id'],x['dur'],round((now-x['ts'])/3600,1),x['cat'][:8],x['title'][:60],sep=' | ')
