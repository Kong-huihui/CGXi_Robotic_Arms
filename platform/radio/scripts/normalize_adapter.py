from pathlib import Path
r=Path(__file__).resolve().parents[1]
for p in (r/'ran/radio/DPDKRF').iterdir():
 if p.suffix in ('.c','.h','.txt'):
  s=p.read_text()
  p.write_text('\n'.join(line.rstrip() for line in s.splitlines())+'\n')
for p in (r/'configs').glob('*.conf'):
 s=p.read_text()
 p.write_text('\n'.join(line.rstrip() for line in s.splitlines())+'\n')
print('Normalized source and configuration line endings')
