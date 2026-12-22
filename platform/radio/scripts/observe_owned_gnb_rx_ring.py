"""Bounded read-only snapshots of one owned gNB's completed RX ring region.

No ptrace attach, process stop, memory writes, RF commands or payload parsing.
Raw IQ stays in the case private directory. These runs are diagnostic only.
"""
from pathlib import Path
import hashlib,json,os,re,struct,subprocess,sys,time

ROOT=Path('/home/yuzhuo/fix_oran/hardware_migration_20261113')
MAIN_SHA='c797f8bf48e1a108627fc765f1d39b7e58df73d1cac9074d77a1a521598efb43'
LOWER_SHA='997d6be5b3f6f84a9e776cdc97520996ba032d2471be9ff05aec643184c31bd8'
FRAME=1228800
PACKET=2048
COUNT=491520 # 4 ms per snapshot; only channel0

def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def ticks(proc):return int((proc/'stat').read_text().rsplit(')',1)[1].split()[19])

def read_ring(read,address,start,count,frame=FRAME):
    assert 0<count<frame and start>=0
    at=start%frame;first=min(count,frame-at)
    data=read(address+at*4,first*4)
    if first<count:data+=read(address,(count-first)*4)
    assert len(data)==count*4
    return data

def valid_span(before,after,start,end):
    # before/after count only complete groups of all8 RF lane packets.
    return after>=before and end<=(before-4)*PACKET and after*PACKET-start<FRAME-PACKET*8

def main(case):
    assert re.fullmatch('[A-Za-z0-9_-]+',case)
    work=ROOT/'private'/case;deadline=time.monotonic()+90
    while time.monotonic()<deadline:
        if (work/'ul-outcome-verification.json').exists():break
        time.sleep(.2)
    else:raise TimeoutError('No owned live UL gate within90s')
    assert work.resolve()==work and not work.is_symlink()
    m=json.loads((work/'manifest.json').read_text());proof=json.loads((work/'ul-outcome-verification.json').read_text())
    assert m['role']=='gnb' and proof['state_verified'] is True
    exe=ROOT/'ran/build-dpdkrf/nr-softmodem';lower=ROOT/'driver-source/OAI_IF/libdpdkrf.so'
    assert sha(exe)==MAIN_SHA==m['files'][str(exe)]
    assert sha(lower)==LOWER_SHA==m['files'][str(lower)]
    pid=int((work/'radio.pid').read_text());proc=Path('/proc')/str(pid);start_ticks=ticks(proc)
    assert (proc/'exe').resolve()==exe and (proc/'cwd').resolve()==work
    assert (proc/'cmdline').read_bytes().rstrip(b'\0').split(b'\0')==[s.encode() for s in m['command'][3:]]
    symbols={}
    for line in subprocess.check_output(['nm','-D','-S','--defined-only',str(lower)],text=True).splitlines():
        fields=line.split()
        if len(fields)==4:symbols[fields[3]]=(int(fields[0],16),int(fields[1],16))
    assert symbols['gDpdkBufRx'][1]==8*FRAME*4 and symbols['lastFrameIdxRx'][1]==16
    maps=(proc/'maps').read_text();matches=[]
    for line in maps.splitlines():
        parts=line.split()
        if len(parts)==6 and parts[-1]==str(lower) and int(parts[2],16)==0:matches.append(int(parts[0].split('-')[0],16))
    assert len(matches)==1;bias=matches[0]
    fd=os.open(proc/'mem',os.O_RDONLY)
    def read(addr,size):
        data=os.pread(fd,size,addr);assert len(data)==size;return data
    def scalar(name,fmt):return struct.unpack(fmt,read(bias+symbols[name][0],struct.calcsize(fmt)))[0]
    out=work/'ring-observation';out.mkdir(mode=0o700,exist_ok=False)
    report={'case':case,'pid':pid,'start_ticks':start_ticks,'main_sha256':MAIN_SHA,'lower_sha256':LOWER_SHA,
            'scope':'Read-only completed RX ring channel0; diagnostic run, no RF calibration or CRC alignment claim',
            'channel':0,'sample_rate_hz':122880000,'complex_int16_little_endian':True,'records':[]}
    try:
        assert scalar('g_frame_samples_num','<i')==FRAME and scalar('g_packs_per_frame','<i')==FRAME//PACKET
        report['slot0_timestamp']=scalar('slot0_timestamp','<Q')
        # Let the controlled TCP load start; the observer has an external120s bound.
        time.sleep(12)
        for index in range(10):
            assert ticks(proc)==start_ticks and (proc/'exe').resolve()==exe
            before=scalar('lastFrameIdxRx','<q');assert before>FRAME//PACKET
            end=(before-4)*PACKET;begin=end-COUNT;mono=time.monotonic_ns();wall=time.time_ns()
            data=read_ring(read,bias+symbols['gDpdkBufRx'][0],begin,COUNT)
            after=scalar('lastFrameIdxRx','<q');elapsed=time.monotonic_ns()-mono
            valid=valid_span(before,after,begin,end)
            row={'index':index,'hardware_sample_start':begin,'sample_count':COUNT,'before_packet':before,'after_packet':after,
                 'wall_ns':wall,'read_elapsed_ns':elapsed,'producer_did_not_reach_copied_region':valid}
            if valid:
                name=f'rx0-{index:02}.iq';(out/name).write_bytes(data);row.update(file=name,sha256=hashlib.sha256(data).hexdigest())
            report['records'].append(row);time.sleep(.25)
        assert ticks(proc)==start_ticks and (proc/'exe').resolve()==exe
        report['completed']=True
    finally:
        os.close(fd);(out/'manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps({'case':case,'valid_snapshots':sum(r['producer_did_not_reach_copied_region'] for r in report['records']),
                      'private_directory':str(out),'memory_access':'read_only','completed':True}),flush=True)

if __name__=='__main__':main(sys.argv[1])
