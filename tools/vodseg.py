import subprocess,sys,os,urllib.request,ssl
from concurrent.futures import ThreadPoolExecutor
vod,fmt,outdir=sys.argv[1],sys.argv[2],sys.argv[3]; wins=sys.argv[4:]
url=subprocess.run(['yt-dlp','-g','-f',fmt,f'https://www.twitch.tv/videos/{vod}'],capture_output=True,text=True).stdout.strip()
base=url.rsplit('/',1)[0]
pl=urllib.request.urlopen(url).read().decode()
init=None; segs=[]; t=0; d=None
for ln in pl.splitlines():
    if ln.startswith('#EXT-X-MAP'): init=ln.split('URI="')[1].split('"')[0]
    elif ln.startswith('#EXTINF'): d=float(ln[8:].split(',')[0])
    elif ln and not ln.startswith('#'): segs.append((t,d,ln)); t+=d
def get(u):
    return urllib.request.urlopen(u if u.startswith('http') else base+'/'+u).read()
initb=get(init) if init else b''
def win(w):
    n,s,e=w.split(':'); s,e=float(s),float(e); o=f'{outdir}/{n}.mp4'
    if os.path.exists(o) and os.path.getsize(o)>10000: return
    sel=[x for x in segs if x[0]+x[1]>s and x[0]<e]
    data=initb+b''.join(get(x[2]) for x in sel)
    raw=o+'.raw.mp4'; open(raw,'wb').write(data)
    off=s-sel[0][0]
    subprocess.run(['ffmpeg','-v','error','-y','-ss',str(off),'-i',raw,'-t',str(e-s),'-c:v','libx264','-preset','veryfast','-crf','18','-c:a','aac','-b:a','192k',o])
    os.remove(raw)
with ThreadPoolExecutor(6) as ex: list(ex.map(win,wins))
