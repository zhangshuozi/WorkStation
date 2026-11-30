def cases():
    for s,k in [('A',0),('FD',2),('AAABAAA',0),('FABAF',1),('CCDCFCC',2),('ABCDEFABCDEF',3),('EDDDDDE',1),('DEEDFFEDE',2)]:
        ans=0
        for l in range(len(s)):
            freq={}
            for r in range(l,len(s)):
                freq[s[r]]=freq.get(s[r],0)+1
                if r-l+1-max(freq.values())<=k: ans=max(ans,r-l+1)
        yield 'small',(s,k),ans
    yield 'isolated',('B'*18000+'A'+'B'*22000,1),40001
    yield 'alternating',('AF'*24000,317),635

from pathlib import Path
import json
data=Path(__file__).resolve().parent/'data'
data.mkdir(exist_ok=True)
for i,(label,args,answer) in enumerate(cases(),1):
    encoded=','.join(json.dumps(x,separators=(',',':')) for x in args)
    (data/f'{i}.in').write_bytes(encoded.encode())
    (data/f'{i}.out').write_bytes((json.dumps(answer,separators=(',',':'))+'\n').encode())
