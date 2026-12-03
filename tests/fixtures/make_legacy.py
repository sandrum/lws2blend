import struct, numpy as np
from PIL import Image
import sys, os
root=os.path.abspath(sys.argv[1] if len(sys.argv)>1 else 'legacy')
for d in ('Objects','Images','Scenes'): os.makedirs(os.path.join(root,d), exist_ok=True)
# checker texture
a=(np.indices((64,64)).sum(0)//8%2*255).astype(np.uint8); Image.fromarray(np.stack([a,a//2,255-a],-1)).save(root+'/Images/checker.png')
def ch(cid,data): 
    d=cid+struct.pack('>I',len(data))+data
    return d+(b'\0' if len(data)&1 else b'')
def sub(cid,data):
    d=cid+struct.pack('>H',len(data))+data
    return d+(b'\0' if len(data)&1 else b'')
def s0(s):
    b=s.encode()+b'\0'
    return b+(b'\0' if len(b)&1 else b'')
def vx(i): return struct.pack('>H',i)
body=b''
body+=ch(b'TAGS',s0('Body')+s0('Glow'))
# layer 0: cube, pivot at (0,1,0)
P=np.array([[x,y,z] for x in (-1,1) for y in (0,2) for z in (-1,1)],float)
faces=[(0,1,3,2),(4,6,7,5),(0,4,5,1),(2,3,7,6),(0,2,6,4),(1,5,7,3)]
body+=ch(b'LAYR',struct.pack('>HH',0,0)+struct.pack('>fff',0,1,0)+s0('Cube'))
body+=ch(b'PNTS',b''.join(struct.pack('>fff',*p) for p in P))
uv=b''.join(vx(i)+struct.pack('>ff',(P[i,0]+1)/2,(P[i,1])/2) for i in range(8))
body+=ch(b'VMAP',b'TXUV'+struct.pack('>H',2)+s0('UVMap')+uv)
# LightWave front faces are clockwise seen from outside; write them as such
pol=b''.join(struct.pack('>H',4)+b''.join(vx(i) for i in f) for f in faces)
body+=ch(b'POLS',b'FACE'+pol)
body+=ch(b'PTAG',b'SURF'+b''.join(vx(i)+struct.pack('>H',0) for i in range(6)))
# layer 1: subpatch plane parented to layer 0
Q=np.array([[x,3,z] for x in (-1,0,1) for z in (-1,0,1)],float)
body+=ch(b'LAYR',struct.pack('>HH',1,0)+struct.pack('>fff',0,3,0)+s0('Top')+struct.pack('>h',0))
body+=ch(b'PNTS',b''.join(struct.pack('>fff',*p) for p in Q))
quads=[(0,1,4,3),(1,2,5,4),(3,4,7,6),(4,5,8,7)]
body+=ch(b'POLS',b'PTCH'+b''.join(struct.pack('>H',4)+b''.join(vx(i) for i in f) for f in quads))
body+=ch(b'PTAG',b'SURF'+b''.join(vx(i)+struct.pack('>H',1) for i in range(4)))
# clip + surfaces
body+=ch(b'CLIP',struct.pack('>I',1)+sub(b'STIL',s0('Images/checker.png')))
imap=s0('\x80')+sub(b'CHAN',b'COLR')+sub(b'ENAB',struct.pack('>H',1))+sub(b'OPAC',struct.pack('>Hf',0,1.0)+vx(0))
blok=sub(b'IMAP',imap)+sub(b'PROJ',struct.pack('>H',5))+sub(b'IMAG',vx(1))+sub(b'VMAP',s0('UVMap'))
surf=s0('Body')+s0('')+sub(b'COLR',struct.pack('>fff',0.8,0.6,0.4)+vx(0))+sub(b'DIFF',struct.pack('>f',1.0)+vx(0))+sub(b'SMAN',struct.pack('>f',1.56))+sub(b'BLOK',blok)
body+=ch(b'SURF',surf)
surf2=s0('Glow')+s0('')+sub(b'COLR',struct.pack('>fff',0.2,0.9,0.3)+vx(0))+sub(b'LUMI',struct.pack('>f',1.0)+vx(0))+sub(b'SMAN',struct.pack('>f',1.56))
body+=ch(b'SURF',surf2)
data=b'LWO2'+body
open(root+'/Objects/test.lwo','wb').write(b'FORM'+struct.pack('>I',len(data))+data)
def env(vals):
    out=[]
    for c,v in enumerate(vals):
        out.append(f'Channel {c}\n{{ Envelope\n  1\n  Key {v} 0 0 0 0 0 0 0 0\n  Behaviors 1 1\n}}')
    return '\n'.join(out)
import math
scene=f"""LWSC
3

FirstFrame 1
LastFrame 1
FrameStep 1
CurrentFrame 1
FramesPerSecond 24

LoadObjectLayer 1 Objects/test.lwo
ShowObject 6 7
ObjectMotion
NumChannels 9
{env([2,0,0, math.radians(30),0,0, 1,1,1])}
PivotPosition 0 1 0
ParentItem 10000002
BoneFalloffType 1
AddBone
BoneName Spine
BoneRestPosition 0 0 0
BoneRestDirection 0 -90 0
BoneRestLength 2
BoneStrength 1
BoneMotion
NumChannels 9
{env([0,0,0, 0,-math.pi/2,0, 1,1,1])}

LoadObjectLayer 2 Objects/test.lwo
ShowObject 6 7
ObjectMotion
NumChannels 9
{env([0,3,0, 0,0,0, 1,1,1])}
PivotPosition 0 3 0
ParentItem 10000000

AddNullObject Rig
ObjectMotion
NumChannels 9
{env([0,0,5, 0,0,0, 1,1,1])}

AddLight
LightName Key
LightMotion
NumChannels 6
{env([5,8,-5, math.radians(-45),math.radians(40),0])}
LightColor 1 0.9 0.8
LightIntensity 3
LightType 0

AddCamera
CameraName Cam
CameraMotion
NumChannels 6
{env([0,3,-12, 0,0,0])}
TargetItem 10000002
ZoomFactor 3.2
FrameSize 640 480
ApertureHeight 0.015

BackdropColor 0.2 0.3 0.4
"""
open(root+'/Scenes/old.lws','w').write(scene)
print(root)
