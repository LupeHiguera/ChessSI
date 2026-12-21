# Synthetic networks for timing and checks: net45t's first layer cut to H columns, without its leaf stream.
import numpy as np, struct, sys
d=open(sys.argv[1],'rb').read(); out=sys.argv[2]
assert d[:4]==b'CSNT'; H,nb,ob,ht,tv=struct.unpack('<5i',d[4:24]); bm=d[24:56]; o=56
def take(t,n):
    global o
    a=np.frombuffer(d,t,n,o); o+=a.nbytes; return a
ft=take('<i2',nb*768*H).reshape(-1,H); fb=take('<i2',H); take('<i2',tv*ht); take('<i2',ht)
ow=take('<i2',ob*(H+ht)).reshape(ob,2,(H+ht)//2); obias=take('<i4',ob); assert o==len(d)
for h in (768,1024):
    c=np.r_[0:h//2,H//2:H//2+h//2]
    def write(name,magic,thr):
        with open(f'{out}/{name}','wb') as f:
            f.write(magic+struct.pack('<3i',h,nb,ob)+(b'' if thr is None else struct.pack('<i',thr.shape[1]))+bm)
            f.write(ft[:,c].tobytes()+fb[c].tobytes())
            if thr is not None: f.write(thr.astype('i1').tobytes())
            f.write(ow[:,:,:h//2].tobytes()+obias.tobytes())
    write(f'o{h}.nnue',b'CSNO',None)
    for T in ((256,512,768) if h==768 else (256,384,512)): write(f'f{h}t{T}.nnue',b'CSNF',np.zeros((60144,T)))
    write(f'f{h}t256rand.nnue',b'CSNF',np.random.default_rng(1).integers(-12,13,(60144,256)))
