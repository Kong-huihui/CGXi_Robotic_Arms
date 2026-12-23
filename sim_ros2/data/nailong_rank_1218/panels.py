from pathlib import Path
import sys, json, subprocess
report=json.loads(Path('compare.json').read_text())
cases=report['cases']
winner=report['models'][0]['step']
opponent=16077 if winner!=16077 else report['models'][1]['step']
if len(sys.argv)>2: winner,opponent=map(int,sys.argv[1:3])
segments=[]
for seed in (42,99):
    for g in range(3):
        dest=Path(f'panel_{winner}_{opponent}_{seed}_{g}.mp4')
        segments.append(dest)
        if dest.exists(): continue
        inp=['ffmpeg','-y','-v','error','-nostdin']
        cells=[]
        labels=[]
        def txt(x,y,text,size=19,color='white'):
            labels.append(f"drawtext=fontfile=/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc:text='{text}':x={x}:y={y}:fontsize={size}:fontcolor={color}")
        txt(22,28,'GR00T   /   4×',24,'0x88e6da')
        txt(22,73,f'随机种子 {seed}',18,'0xc0cede')
        for k,s in enumerate((winner,opponent)):
            x=224+k*848
            txt(x+317,18,f'CHECKPOINT   {s}',23,'0x88e6da' if k==0 else '0xffdc99')
            txt(x+170,73,'横梁相机',18,'0xc0cede')
            txt(x+594,73,'右腕相机',18,'0xc0cede')
        for i in range(4):
            c=cases[4*g+i]; idx=c['id']
            yy=120+240*i
            labels.append(f'drawbox=x=0:y={yy}:w=1920:h=2:c=0x345061:t=fill')
            txt(22,yy+44,f'{idx:02d}',27,'0x88e6da')
            txt(22,yy+91,('仰卧' if c['face']=='up' else '俯卧')+('   头左' if c['head']=='left' else '   头右')+f"   {c['edge_deg']:+d}°")
            txt(22,yy+130,f"横向 {c['dx_mm']:+d} mm",17,'0xc3d1e0')
            txt(22,yy+161,f"向内 {c['inward_mm']} mm",17,'0xc3d1e0')
            for k,s in enumerate((winner,opponent)):
                inp+=['-threads','1','-i',f'm{s}_{seed}/case{idx}.mp4']
                row=next(r for r in report['records'] if (s,seed,idx)==(r['step'],r['seed'],r['scene']))
                label='精度达标' if row['precise'] else ('落纸' if row['placed'] else '未落纸')
                x=224+k*848
                labels.append(f"drawbox=x={x+7}:y={yy+7}:w=222:h=32:c=0x0b1e34@0.83:t=fill:enable='gte(t,16)'")
                txt(x+15,yy+13,f"{label}  /  偏差 {row['error_mm']:.1f} mm",16,'0x9ff5de' if row['placed'] else '0xffb29d')
                labels[-1]+=":enable='gte(t,16)'"
            cells.append(f"[{2*i}:v][{2*i+1}:v]hstack[r{i}]")
        labels.append('drawbox=x=1070:y=10:w=4:h=1070:c=0x102338:t=fill')
        vf=';'.join(cells)+';[r0][r1][r2][r3]vstack=inputs=4,pad=1920:1080:224:120:color=0x122236,'+','.join(labels)
        subprocess.run(inp+['-filter_complex_threads','2','-filter_complex',vf,'-c:v','libx264','-threads','4','-crf','18','-preset','veryfast','-pix_fmt','yuv420p','-movflags','+faststart',str(dest)],check=True)
        print('created',dest,flush=True)
Path('concat.txt').write_text(''.join("file '"+p.name+"'\n" for p in segments))
subprocess.run(['ffmpeg','-loglevel','error','-y','-f','concat','-safe','1','-i','concat.txt','-c','copy','-movflags','+faststart','match.mp4'],check=True)

