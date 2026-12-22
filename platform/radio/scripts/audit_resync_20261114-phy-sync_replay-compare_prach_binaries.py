"""Single read-only SSH session, fixed owned binaries, hash-bound objdump only."""
import hashlib
import json
import re
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import remote_ops

OUT = Path(__file__).resolve().parent / "private/prach-binaries"
FUNCTIONS = ["get_prach_tx_power", "compute_nr_SSB_PL", "generate_nr_prach", "nr_ue_ssb_rsrp_measurements", "nr_ue_init_mac", "nr_ue_scheduled_response"]
REMOTE = r'''
import hashlib,json,subprocess,re,struct
from pathlib import Path
R=Path('/home/kong/fix_oran/hardware_migration_20261113')
items={
'long170':(R/'backups/ue-cell-search-20261114T081852/before/nr-uesoftmodem','5e62a5a6f8669898d5b2b093d48971fd2463351026aa70741eaed0bfad18f5a7'),
'current':(R/'ran/build-dpdkrf/nr-uesoftmodem','3e7be767665a241c3ad25e91808d091774ccbb4baf9b4a8e742ae02487597031')}
functions=FUNCTIONS_JSON
out={}
for label,(p,expected) in items.items():
    assert p.resolve().is_relative_to(R)
    data=p.read_bytes(); observed=hashlib.sha256(data).hexdigest(); assert observed==expected,(label,observed)
    entry={'path':str(p),'sha256':observed,'size':len(data),'functions':{}}
    segments=[]
    phoff=struct.unpack_from('<Q',data,32)[0]
    phentsize,phnum=struct.unpack_from('<HH',data,54)
    for i in range(phnum):
        typ,flags,off,vaddr,paddr,filesz,memsz,align=struct.unpack_from('<IIQQQQQQ',data,phoff+i*phentsize)
        if typ==1:segments.append((off,vaddr,filesz))
    entry['io_stdin_strings']={}
    for f in functions:
        result=subprocess.run(['objdump','-d','--insn-width=16','--disassemble='+f,str(p)],check=True,capture_output=True,text=True,timeout=10)
        assert '<'+f+'>:' in result.stdout,f
        entry['functions'][f]=result.stdout
        for address,symbol in re.findall(r'#\s*([0-9a-f]+)\s+<(_IO_stdin_used\+0x[0-9a-f]+)>',result.stdout):
            addr=int(address,16)
            offsets=[off+addr-vaddr for off,vaddr,size in segments if vaddr<=addr<vaddr+size]
            assert len(offsets)==1
            value=data[offsets[0]:offsets[0]+1024].split(b'\0',1)[0]
            assert len(value)<1024
            entry['io_stdin_strings'][symbol]={'length':len(value),'sha256':hashlib.sha256(value).hexdigest(),'bytes_hex':value.hex()}
    assert hashlib.sha256(p.read_bytes()).hexdigest()==expected
    out[label]=entry
print(json.dumps(out))
'''.replace('FUNCTIONS_JSON', repr(FUNCTIONS))

def normalized(asm,strings):
    result=[]
    for line in asm.splitlines():
        m=re.match(r'^\s*[0-9a-f]+:\s+((?:[0-9a-f]{2}\s+)+)\s*([^\t]+.*)$',line)
        if not m: continue
        ins=m.group(2).strip()
        # Decode same operands but ignore relocation/layout addresses only when
        # objdump provides a named destination. Retain all field displacements.
        ins=re.sub(r'\b[0-9a-f]+\s+<([^>]+)>',r'<\1>',ins)
        ins=re.sub(r'(#\s*)[0-9a-f]+',r'\1ADDR',ins)
        if '%rip' in ins:
            ins=re.sub(r'-?0x[0-9a-f]+(?=\(%rip\))','DISP',ins)
        for symbol,item in strings.items():
            ins=ins.replace('<'+symbol+'>','<RODATA_STRING_SHA256:'+item['sha256']+'>')
        result.append(ins)
    return result

def main():
    client=remote_ops.connect('ue')
    try:
        _,stdout,stderr=client.exec_command('sudo -n python3 -c '+shlex.quote(REMOTE),timeout=90)
        raw=stdout.read(); err=stderr.read().decode(); rc=stdout.channel.recv_exit_status()
        assert rc==0,(rc,err[:1000])
    finally: client.close()
    data=json.loads(raw)
    OUT.mkdir(parents=True,exist_ok=True)
    (OUT/'raw.json').write_bytes(raw)
    summary={'mode':'read-only fixed-path sha-gated objdump, no execution/install/RF','binaries':{},'functions':{}}
    for label,item in data.items():
        summary['binaries'][label]={k:v for k,v in item.items() if k not in ['functions','io_stdin_strings']}
        for f,asm in item['functions'].items():
            (OUT/(label+'-'+f+'.asm')).write_text(asm,encoding='utf-8')
    for f in FUNCTIONS:
        a=normalized(data['long170']['functions'][f],data['long170']['io_stdin_strings']); b=normalized(data['current']['functions'][f],data['current']['io_stdin_strings'])
        assert a and b
        summary['functions'][f]={'instruction_counts':[len(a),len(b)],'layout_normalized_instructions_equal':a==b,'normalized_sha256':[hashlib.sha256('\n'.join(x).encode()).hexdigest() for x in [a,b]],'first_differences':[{'index':i,'long170':x,'current':y} for i,(x,y) in enumerate(zip(a,b)) if x!=y][:8]}
    summary['comparison_limit']='Address normalization preserves stack/struct displacements and named call targets. Relocated IO_stdin_used references are replaced by the SHA256 of their actual NUL-terminated ELF file bytes (PT_LOAD mapped), not discarded. Equality excludes inspected function changes but not every program object or runtime state.'
    target=OUT.parent.parent/'prach-binary-comparison.json'
    target.write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,indent=2))

if __name__=='__main__':main()
