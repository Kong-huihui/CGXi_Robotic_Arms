from feed import *
for name in sys.argv[1:]:
    folder=Path(name)
    data=dict(np.load(folder/'results.npz'))
    for j,c in enumerate(cases):
        movie=folder.resolve()/f'case{j+1}.mp4'
        if movie.exists(): continue
        pose=data['pose'][:,j]
        free=0;z=[]
        for a in np.clip((pose[:,2]-.847)/.021,0.,1.):
            free=min(a,free-np.expm1(-1/3)*(a-free))
            z.append(free)
        s=slice(None,None,8)
        inputs=matrices(c['face'],data['arm'][s,j],pose[s],data['comp'][s,j],np.array(z)[s])
        dest=movie.with_suffix('.tmp.mp4')
        cmd=f"./draw {c['face']}.bin | ffmpeg -v error -nostdin -y -threads 1 -f rawvideo -s 424x480 -pix_fmt rgba -r 30 -i - -filter_complex_threads 1 -filter_complex '[0:v]split[a][b];[a]crop=424:240:0:0[top];[b]crop=424:240:0:240[wrist];[top][wrist]hstack' -threads 2 -c:v libx264 -preset veryfast -crf 15 -pix_fmt yuv420p -movflags +faststart {dest}"
        subprocess.run(['bash','-o','pipefail','-c',cmd],cwd=D,input=inputs.tobytes(),check=True,env=dict(os.environ,__GL_SHADER_DISK_CACHE='0',__EGL_VENDOR_LIBRARY_FILENAMES='/usr/share/glvnd/egl_vendor.d/10_nvidia.json'))
        dest.rename(movie)
    print('ready',folder,flush=True)
