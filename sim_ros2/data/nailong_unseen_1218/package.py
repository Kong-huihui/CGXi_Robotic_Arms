import csv, json, zipfile, hashlib, re
from pathlib import Path
from html.parser import HTMLParser
class Media(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items=[]
    def handle_starttag(self,name,attrs):
        files=dict(attrs)
        for k in ('href','src'):
            if k in files:self.items.append(files[k])
doc=Media()
doc.feed(Path('report.html').read_text())
assert len(doc.items)==13 and len(set(doc.items))==13
all_files=['report.html']+doc.items+['trial1/summary.json','trial2/summary.json']
for d in ['trial1','trial2']:
    all_files.extend(f'{d}/scene_{i}.csv' for i in range(1,5))
    assert len(json.loads(Path(d+'/summary.json').read_text()))==4
    assert len(re.findall('^STEP ',Path(d+'.log').read_text(),re.MULTILINE))>=20
assert len(list(csv.DictReader(open('combined.csv'))))==8
for item in all_files:assert Path(item).stat().st_size
Path('SHA256SUMS').write_text(''.join(hashlib.sha256(Path(f).read_bytes()).hexdigest()+'  '+f+'\n' for f in all_files))
with zipfile.ZipFile('nailong_eval.zip','w') as z:
    for item in all_files+['SHA256SUMS']: z.write(item)
with zipfile.ZipFile('nailong_eval.zip') as z: assert z.testzip() is None
print('REPORT_OK')
