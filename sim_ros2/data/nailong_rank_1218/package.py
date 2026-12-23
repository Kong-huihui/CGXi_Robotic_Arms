from pathlib import Path
import base64, json, hashlib, zipfile, csv, os
payload=Path('compare.json').read_text()
data=json.loads(payload)
assert len(data['models'])==8 and len(data['records'])==192 and len(data['traces'])==192
assert len(set((r['step'],r['scene'],r['seed']) for r in data['records']))==192
for r in data['records']:
    trace=data['traces'][f"{r['step']}-{r['seed']}-{r['scene']}"]
    assert len(trace)==158 and abs(trace[-1][0]-r['final_x'])<=.06 and abs(trace[-1][1]-r['final_y'])<=.06
    c=data['cases'][r['scene']-1]
    assert abs(trace[0][0]-c['x_mm'])<.2 and abs(trace[0][1]-c['y_mm'])<.2
assert len(list(csv.DictReader(open('results.csv'))))==192
assert len(list(csv.DictReader(open('approach.csv'))))==24
m=data['models']
assert Path('concat.txt').read_text().splitlines()==[f"file 'panel_{m[0]['step']}_{m[1]['step']}_{seed}_{g}.mp4'" for seed in (42,99) for g in range(3)]
html=Path('report.html').read_text()
assert payload in html and '__APPROACH__' not in html and 'data:image/png;base64,'+base64.b64encode(Path('approach.png').read_bytes()).decode() in html
files=['summary.md','report.html','comparison.png','match.mp4','ranking.csv','results.csv','layout.json','approach.csv','approach.png','compare.json']
def digest(x):
    return hashlib.sha256(Path(x).read_bytes()).hexdigest()
Path('SHA256SUMS').write_text(''.join(f"{digest(name)}  {name}\n" for name in files))
with zipfile.ZipFile('nailong_comparison.tmp','w') as z:
    for name in files+['SHA256SUMS']:
        z.write(name,compress_type=zipfile.ZIP_STORED if name.endswith(('.mp4','.png')) else zipfile.ZIP_DEFLATED)
with zipfile.ZipFile('nailong_comparison.tmp') as z:
    assert z.testzip() is None
    for row in z.read('SHA256SUMS').decode().splitlines():
        sig,name=row.split('  ')
        assert sig==hashlib.sha256(z.read(name)).hexdigest()
os.replace('nailong_comparison.tmp','nailong_comparison.zip')
print('VERIFIED',len(data['records']),'trials,',len(files),'files, zip bytes',Path('nailong_comparison.zip').stat().st_size)

