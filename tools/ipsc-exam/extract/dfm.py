import struct
class R:
    def __init__(s,b): s.b=b; s.i=0
    def u8(s): v=s.b[s.i]; s.i+=1; return v
    def take(s,n): v=s.b[s.i:s.i+n]; s.i+=n; return v
    def sstr(s): n=s.u8(); return s.take(n).decode('latin1')
    def value(s):
        t=s.u8()
        if t==0: return None
        if t==1:
            out=[]
            while s.b[s.i]!=0: out.append(s.value())
            s.i+=1; return out
        if t==2: return struct.unpack('<b',s.take(1))[0]
        if t==3: return struct.unpack('<h',s.take(2))[0]
        if t==4: return struct.unpack('<i',s.take(4))[0]
        if t==5: s.take(10); return 'ext'
        if t in (6,7): return s.sstr()
        if t==8: return False
        if t==9: return True
        if t==0xA: n=struct.unpack('<I',s.take(4))[0]; return s.take(n)
        if t==0xB:
            out=[]
            while True:
                x=s.sstr()
                if not x: break
                out.append(x)
            return set(out)
        if t==0xC: n=struct.unpack('<I',s.take(4))[0]; return s.take(n).decode('cp1251')
        if t==0xD: return None
        if t==0xE:
            items=[]
            while s.b[s.i]!=0:
                if s.b[s.i] in (2,3,4): s.value()
                assert s.u8()==1
                items.append(s.props())
            s.i+=1; return items
        if t==0xF: return struct.unpack('<f',s.take(4))[0]
        if t==0x12: n=struct.unpack('<I',s.take(4))[0]; return s.take(2*n).decode('utf-16le')
        if t==0x13: return struct.unpack('<q',s.take(8))[0]
        if t==0x14: n=struct.unpack('<I',s.take(4))[0]; return s.take(n).decode('utf-8')
        if t==0x15: return struct.unpack('<d',s.take(8))[0]
        raise ValueError('type %x at %d'%(t,s.i))
    def props(s):
        d={}
        while s.b[s.i]!=0:
            k=s.sstr(); d[k]=s.value()
        s.i+=1; return d
def parse_coll(hexstr):
    b=bytes.fromhex(hexstr); r=R(b); return r.value()
def parse_tpf0(hexstr):
    b=bytes.fromhex(hexstr); assert b[:4]==b'TPF0'; r=R(b); r.i=4
    cls=r.sstr(); name=r.sstr(); return cls,name,r.props()
