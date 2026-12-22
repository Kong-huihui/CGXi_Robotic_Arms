#!/usr/bin/env python3
"""Validate an existing data session. Apply a single UPF host route only with --apply."""
from pathlib import Path
import argparse, fcntl, ipaddress, json, os, re, select, subprocess, termios, time, tty

UPF = '10.45.0.1'
def require(ok, reason):
    if not ok:
        raise SystemExit(reason)

def run(*args):
    return subprocess.check_output(args, text=True, timeout=12, env={**os.environ,'LC_ALL':'C'}).strip()

def single(seq, what):
    require(len(seq)==1, f'Expected one {what}, found {len(seq)}')
    return seq[0]

def matches(parent):
    try:
        return (parent/'idVendor').read_text().strip()=='2c7c' and (parent/'idProduct').read_text().strip()=='0900'
    except OSError:
        return False

def ecm():
    dev=single([p for p in Path('/sys/class/net').iterdir()
                if (p/'device/driver').resolve().name=='cdc_ether' and matches((p/'device').resolve().parent)],'RM500U ECM')
    root=(dev/'device').resolve().parent
    at=single([p for p in Path('/sys/class/tty').glob('ttyUSB*')
               if (p/'device').resolve().parent.parent==root and
               ((p/'device').resolve().parent/'bInterfaceNumber').read_text().strip()=='04'],'AT interface 04')
    props=run('udevadm','info','-q','property',str(dev))
    require('NM_UNMANAGED=1' in props.splitlines(),'Install the dedicated ECM udev rule first')
    port='/dev/'+at.name
    require(subprocess.run(['fuser','-s',port]).returncode==1,'AT port busy')
    fd=os.open(port,os.O_RDWR|os.O_NOCTTY|os.O_NONBLOCK)
    old=termios.tcgetattr(fd)
    def query(cmd):
        buf_out=(cmd+'\r').encode('ascii')
        end=time.monotonic()+2
        while buf_out:
            left=end-time.monotonic()
            require(left>0 and bool(select.select([],[fd],[],left)[1]),'AT port write timeout')
            try:sent=os.write(fd,buf_out)
            except BlockingIOError:continue
            require(sent>0,'AT port closed')
            buf_out=buf_out[sent:]
        buf=b''
        end=time.monotonic()+2
        while time.monotonic()<end and select.select([fd],[],[],.7)[0]:
            try:chunk=os.read(fd,4096)
            except BlockingIOError:continue
            if not chunk:break
            buf+=chunk
            if b'\r\nOK' in buf or b'ERROR' in buf:break
        return buf.decode('ascii',errors='replace')
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        tty.setraw(fd)
        query('AT')
        time.sleep(.2)
        termios.tcflush(fd,termios.TCIFLUSH)
        require(any('OK' in query('AT') for _ in range(3)),'No response from modem')
        cell=query('AT+QENG="servingcell"')
        require(re.search(r'"NR5G-SA","TDD",0*1,01,[0-9A-Fa-f]+,0,[0-9A-Fa-f]+,623328,78,',cell),'Not on the expected lab cell')
        require(re.search(r'\+CGDCONT:\s*2,"IP","internet"',query('AT+CGDCONT?')),'Wrong CID 2 APN')
        m=re.search(r'\+QNETDEVSTATUS:\s*([0-9.]+),',query('AT+QNETDEVSTATUS=2'))
        require(m,'Waiting for ECM automatic dial')
        return dev.name,m.group(1),None
    finally:
        termios.tcsetattr(fd,termios.TCSANOW,old)
        os.close(fd)

def qmi():
    def kv(flag,obj):
        return dict(tuple(x.strip() for x in line.split(':',1)) for line in run('mmcli',flag,obj,'-K').splitlines() if ':' in line)
    ids=re.findall(r'/Modem/(\d+) [^\n]*RM520N-GL',run('mmcli','-L'))
    m=kv('-m',single(ids,'RM520N-GL'))
    require(m.get('modem.3gpp.operator-code')=='00101' and m.get('modem.generic.access-technologies.value[1]')=='5gnr','Not on 00101 NR')
    choices=[]
    for k,v in m.items():
        if '.bearers.value[' not in k:continue
        b=kv('-b',v)
        if b.get('bearer.status.connected')=='yes' and b.get('bearer.properties.apn')=='internet':
            choices.append(b)
    b=single(choices,'active internet bearer')
    dev=b['bearer.status.interface']
    require(re.fullmatch(r'wwan[0-9]+',dev),'Unexpected QMI interface')
    return dev,b['bearer.ipv4-config.address'],int(b['bearer.ipv4-config.mtu'])

def main():
    arg=argparse.ArgumentParser(description=__doc__)
    arg.add_argument('ue',choices=('UE3','UE4'))
    arg.add_argument('--apply',action='store_true')
    a=arg.parse_args()
    require(os.geteuid()==0,'Run on the UE host with sudo')
    dev,addr,mtu=(ecm if a.ue=='UE3' else qmi)()
    def valid(x):
        return ipaddress.ip_address(x) in ipaddress.ip_network('10.45.0.0/24') and 2<=int(x.split('.')[-1])<=254
    require(valid(addr),'Unexpected PDU address')
    links=json.loads(run('ip','-j','-4','addr','show','dev',dev))
    info=links[0].get('addr_info',[]) if links else []
    require(len(info)<=1 and all(i['prefixlen']==32 and valid(i['local']) for i in info),'Unexpected existing IPv4')
    routes=json.loads(run('ip','-j','-4','route','show','exact',UPF+'/32'))
    require(all(r.get('dev')==dev and not r.get('gateway') for r in routes),'Existing UPF route conflict')
    default=run('ip','-4','route','show','default')
    require('dev '+dev+' ' not in default+' ','Modem has a default route')
    print(a.ue,dev,addr,'->',UPF)
    if not a.apply:return
    if mtu is not None:
        require(1280<=mtu<=1500,'Unexpected MTU')
        run('ip','link','set','dev',dev,'mtu',str(mtu),'up')
    else:
        run('ip','link','set','dev',dev,'up')
    old=info[0]['local'] if info else None
    if old!=addr:run('ip','-4','addr','add',addr+'/32','dev',dev)
    run('ip','-4','route','replace',UPF+'/32','dev',dev,'src',addr,'scope','link')
    if old and old!=addr:run('ip','-4','addr','del',old+'/32','dev',dev)
    require(default==run('ip','-4','route','show','default'),'Default changed externally')
    require('dev '+dev+' ' in run('ip','-4','route','get',UPF,'from',addr)+' ','Route verification failed')
    print(run('ping','-n','-c','3','-i','0.25','-W','2','-I',addr,UPF).splitlines()[-1])

if __name__=='__main__':
    main()
