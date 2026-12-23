from feed import *
trial=Path(sys.argv[1])
d=dict(np.load(trial/'results.npz'))
n=len(d['pose'])
# 60 Hz poses subsampled to 30 fps at 4x.
for j,c in enumerate(cases):
    pose=d['pose'][:,j]
    free=0;z=[]
    for a in np.clip((pose[:,2]-.847)/.021,0.,1.):
        free=min(a,free-np.expm1(-1/3)*(a-free));z.append(free)
    s=slice(None,None,8)
    inputs=matrices(c['face'],d['arm'][s,j],pose[s],d['comp'][s,j],np.array(z)[s])
    cmd=f"./draw {c['face']}.bin | ffmpeg -v error -nostdin -y -threads 1 -f rawvideo -s 424x480 -pix_fmt rgba -r 30 -i - -filter_complex_threads 1 -filter_complex '[0:v]split[a][b];[a]crop=424:240:0:0[top];[b]crop=424:240:0:240[wrist];[top][wrist]hstack' -threads 3 -c:v libx264 -crf 15 -pix_fmt yuv420p -movflags +faststart {trial.resolve()}/case{j+1}.mp4"
    subprocess.run(['bash','-o','pipefail','-c',cmd],cwd=D,input=inputs.tobytes(),check=True,env=dict(os.environ,__GL_SHADER_DISK_CACHE='0',__EGL_VENDOR_LIBRARY_FILENAMES='/usr/share/glvnd/egl_vendor.d/10_nvidia.json'))
args=['ffmpeg','-y','-loglevel','error','-nostdin']
for i in range(1,5):args+=['-threads','1','-i',str(trial/f'case{i}.mp4')]
vf='[0:v][1:v][2:v][3:v]vstack=inputs=4,pad=1064:1024:216:64:color=0x122236'
def label(x,y,text,size=19,color='white'):
    global vf
    vf+=f",drawtext=fontfile=/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc:text='{text}':x={x}:y={y}:fontsize={size}:fontcolor={color}"
label(22,22,'GR00T   /   4×',23,'0x7fdef5')
label(365,21,'横梁相机',22)
label(785,21,'右腕相机',22)
for i,c in enumerate(cases):
    yy=64+i*240
    vf+=f",drawbox=x=0:y={yy}:w=1064:h=2:c=0x32475e:t=fill"
    label(22,yy+51,'0'+str(i+1),25,'0x7fdef5')
    label(22,yy+94,('仰卧' if c['face']=='up' else '俯卧')+('   头左' if c['head']=='left' else '   头右')+f"   {c['edge_deg']:+d}°")
    label(22,yy+130,f"横向 {c['dx_mm']:+d} mm",17,'0xc3d1e0')
    label(22,yy+160,f"向内 {c['inward_mm']} mm",17,'0xc3d1e0')
subprocess.run(args+['-filter_complex_threads','2','-filter_complex',vf,'-c:v','libx264','-threads','4','-crf','16','-pix_fmt','yuv420p','-movflags','+faststart',str(trial/'closed_loop_4x.mp4')],check=True)

