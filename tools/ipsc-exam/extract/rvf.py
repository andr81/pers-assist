import re,binascii
def rvf_items(s):
    """yield (header_tuple, [lines]) from text RVF"""
    lines=s.split('\r\n'); i=0; out=[]
    while i<len(lines):
        ln=lines[i]
        m=re.fullmatch(r'(-?\d+) (-?\d+) (-?\d+) (-?\d+) (-?\d+) (-?\d+)(.*)',ln)
        if m:
            h=[int(x) for x in m.groups()[:6]]
            cnt=h[1]; data=lines[i+1:i+1+cnt]; out.append((h,data,m.group(7))); i+=1+cnt
        else: i+=1
    return out
def hexu(x):
    try: return binascii.unhexlify(x).decode('utf-16le')
    except Exception: return None
def rvf_text(s):
    paras=[];cur=''
    for h,data,rest in rvf_items(s):
        st,cnt,para=h[0],h[1],h[2]
        if para!=-1 and cur: paras.append(cur); cur=''
        if st>=0:
            for x in data:
                t=hexu(x); 
                if t is not None: cur+=t
        else:
            cur+='[ITEM%d]'%st
    if cur: paras.append(cur)
    return paras
