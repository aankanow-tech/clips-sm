import json,subprocess,sys,os
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,''+__import__('os').path.join(__import__('os').path.dirname(__import__('os').path.abspath(__file__)),'scripts')+'')
from analyze import safe_transcribe
import numpy as np
ids=sys.argv[1:]; L={x['id']:x for x in json.load(open('list.json'))}
def dl(i):
    o=f'hi/{i}.mp4'
    if not os.path.exists(o):
        x=L[i]
        if x['plat']=='kick': subprocess.run(['ffmpeg','-v','error','-y','-i',x['url'],'-c','copy','-bsf:a','aac_adtstoasc',o])
        else: subprocess.run(['yt-dlp','-q','-f','best[height<=1080]','-o',o,x['url']])
    subprocess.run(['ffmpeg','-v','error','-y','-ss','3','-i',o,'-vf','drawgrid=w=80:h=80:t=1:c=red@0.6,scale=960:-1','-frames:v','1',f'out/{i}-grid.jpg'])
with ThreadPoolExecutor(6) as ex: list(ex.map(dl,ids))
from faster_whisper import WhisperModel
m=WhisperModel('small.en',compute_type='int8')
for i in ids:
    a=np.frombuffer(subprocess.run(['ffmpeg','-v','error','-i',f'hi/{i}.mp4','-f','f32le','-ac','1','-ar','16000','-'],capture_output=True).stdout,np.float32)
    seg,_=safe_transcribe(m,a)
    w=[{'w':x.word.strip(),'s':x.start,'e':x.end} for s in seg for x in s.words]
    json.dump(w,open(f'out/{i}-words.json','w'))
    print('\n##',i,' '.join(f"{x['w']}@{x['s']:.1f}" for x in w))
