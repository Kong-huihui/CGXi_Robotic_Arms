"""Restore the SO101 DPDK host settings lost on reboot, before either radio starts."""
import argparse
import fcntl
import json
from pathlib import Path
import subprocess

PAGES=Path('/sys/kernel/mm/hugepages/hugepages-2048kB/nr_hugepages')
TARGET=2048
PCI={
    'gnb':{'0000:05:00.0':('enp5s0f0np0','0x15b3','0x1019')},
    'ue':{'0000:06:00.0':('enp6s0f0','0x8086','0x10fb'),
          '0000:06:00.1':('enp6s0f1','0x8086','0x10fb')},
}

def run(*args):
    return subprocess.check_output(args,text=True,stderr=subprocess.STDOUT).strip()

def require(ok,message):
    if not ok:raise RuntimeError(message)

def state(role):
    route=json.loads(run('ip','-j','route','get','10.249.26.1'))[0]['dev']
    require(route=={'gnb':'enp4s0','ue':'enp5s0'}[role],'Unexpected management route: '+route)
    require(run('findmnt','-n','-o','FSTYPE','/dev/hugepages')=='hugetlbfs'
            and 'pagesize=2M' in run('findmnt','-n','-o','OPTIONS','/dev/hugepages'),'Missing 2 MiB hugetlbfs mount')
    nics={}
    for pci,(name,vendor,device) in PCI[role].items():
        base=Path('/sys/bus/pci/devices')/pci
        require((base/'vendor').read_text().strip()==vendor and (base/'device').read_text().strip()==device,'Unexpected device at '+pci)
        driver=(base/'driver').resolve(strict=True).name if (base/'driver').is_symlink() else 'unbound'
        nics[pci]={'driver':driver}
        if role=='ue':
            group={p.name for p in (base/'iommu_group/devices').iterdir()}
            require(pci in group and group<=set(PCI[role]),'Unexpected IOMMU group at '+pci)
            require(driver in ('ixgbe','vfio-pci','unbound'),'Unexpected UE driver: '+driver)
            if driver!='ixgbe':continue
        else:require(driver=='mlx5_core','Unexpected gNB driver: '+driver)
        nic=Path('/sys/class/net')/name
        require((nic/'device').resolve()==base.resolve() and not (nic/'master').exists(),'Unexpected network interface: '+name)
        addr=json.loads(run('ip','-j','addr','show','dev',name))[0]
        require(all(a.get('scope')=='link' and a['family']=='inet6' for a in addr['addr_info']),'Routed address present: '+name)
        for family in ('-4','-6'):
            routes=json.loads(run('ip','-j',family,'route','show','table','all','dev',name))
            require(all(family=='-6' and r.get('dst','').startswith(('fe80:','ff00:')) for r in routes),'Routed interface: '+name)
        nics[pci].update(mtu=addr['mtu'],up='UP' in addr['flags'])
        if role=='gnb':
            try:nics[pci]['speed_mbps']=int((nic/'speed').read_text())
            except OSError:nics[pci]['speed_mbps']=-1
    return {'hugepages_2m':int(PAGES.read_text()),'management':route,'nics':nics}

def pending(role,s):
    if role=='ue':return [pci for pci,nic in s['nics'].items() if nic['driver']!='vfio-pci']
    return [pci for pci,nic in s['nics'].items() if nic['mtu']!=9000 or not nic['up'] or nic['speed_mbps']!=40000]

def prepare(role,apply):
    before=state(role);todo=pending(role,before);pages=before['hugepages_2m']
    if apply and (todo or pages<TARGET):
        active={'nr-softmodem','nr-uesoftmodem','dpdk-testpmd','testpmd'}
        for p in Path('/proc').glob('[0-9]*/comm'):
            try:name=p.read_text().strip()
            except (FileNotFoundError,ProcessLookupError):continue
            require(name not in active,'Stop the active RF/DPDK process before reconfiguring the host: '+name)
        if pages<TARGET:
            mem=next(int(x.split()[1]) for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:'))
            require(mem>2048*(TARGET-pages)+2*1024*1024,'Insufficient available RAM for DPDK hugepages')
            PAGES.write_text(str(TARGET)+'\n')
            require(int(PAGES.read_text())>=TARGET,'Could not reserve the 2 MiB hugepages')
        if role=='gnb' and todo:
            name=PCI[role][todo[0]][0]
            run('ip','link','set','dev',name,'mtu','9000','up')
            if before['nics'][todo[0]]['speed_mbps']!=40000:
                run('ethtool','-s',name,'speed','40000','duplex','full','autoneg','off')
        if role=='ue' and todo:
            run('modprobe','vfio-pci')
            for pci in todo:
                if before['nics'][pci]['driver']=='ixgbe':
                    run('ip','link','set','dev',PCI[role][pci][0],'down')
            run('python3','/home/kong/fix_oran/hardware_migration_20261113/dpdk-source/usertools/dpdk-devbind.py','--bind=vfio-pci',*todo)
    after=state(role) if apply else before
    ready=after['hugepages_2m']>=TARGET and not pending(role,after)
    if apply:require(ready,'DPDK port or memory not ready after configuration: '+str(after))
    return dict(role=role,ready=ready,changed=before!=after,before=before,after=after)

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role',choices=PCI)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if args.apply:
        with open('/run/so101-dpdk-preflight.lock','a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            result=prepare(args.role,True)
    else:
        result=prepare(args.role,False)
    print(json.dumps(result))
