"""Read-only gNB SFTP navigation for pre-migration USRP evidence."""
import hashlib
import json
import stat
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import remote_ops

DEST=ROOT/'private_snapshots/x310_resources'
DEST.mkdir(parents=True,exist_ok=True)
DOCUMENTS={
    'handover.md':'/home/yuzhuo/fix_oran/handover_20261111/网联具身智能平台_基站与UE交接文档.md',
    'paper_FINAL_RESULTS.txt':'/home/yuzhuo/fix_oran/paper_platform_20261108/FINAL_RESULTS.txt',
    'paper_SELECTED_PROFILE.txt':'/home/yuzhuo/fix_oran/paper_platform_20261108/SELECTED_PROFILE.txt',
    'paper_REPRODUCE.txt':'/home/yuzhuo/fix_oran/paper_platform_20261108/REPRODUCE.txt',
    'paper_LONG_RUN_PROTOCOL.txt':'/home/yuzhuo/fix_oran/paper_platform_20261108/LONG_RUN_PROTOCOL.txt',
    'own100_README.txt':'/home/yuzhuo/fix_oran/own_100m_20261108/README.txt',
    'own100_FINAL_RESULTS.txt':'/home/yuzhuo/fix_oran/own_100m_20261108/FINAL_RESULTS.txt',
    'own100_final_runtime_state.json':'/home/yuzhuo/fix_oran/own_100m_20261108/evidence/final_runtime_state.json',
}

def main():
    client=remote_ops.connect('gnb')
    result={'scope':'gnb SFTP read-only, no UE connections','documents':{},'listing':{}}
    try:
        sftp=client.open_sftp()
        for name,path in DOCUMENTS.items():
            try:
                with sftp.open(path,'rb') as f:data=f.read()
                (DEST/name).write_bytes(data)
                result['documents'][name]={'remote_path':path,'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
            except OSError as e:result['documents'][name]={'remote_path':path,'error':type(e).__name__}
        for base in ['/home/yuzhuo/fix_oran/paper_platform_20261108/evidence','/home/yuzhuo/fix_oran/paper_platform_20261108/capacity','/home/yuzhuo/fix_oran/own_100m_20261108/evidence']:
            found=[]
            def walk(path,depth):
                try:entries=sftp.listdir_attr(path)
                except OSError:return
                for entry in sorted(entries,key=lambda e:e.filename):
                    child=path+'/'+entry.filename
                    if stat.S_ISDIR(entry.st_mode):
                        found.append({'path':child,'directory':True})
                        if depth<3 and len(found)<2500:walk(child,depth+1)
                    else:found.append({'path':child,'bytes':entry.st_size})
            walk(base,0)
            result['listing'][base]=found
        (DEST/'navigation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
        print(json.dumps({'documents':result['documents'],'listing_counts':{k:len(v)for k,v in result['listing'].items()}},ensure_ascii=False))
    finally:client.close()

if __name__=='__main__':
    sys.stdout.reconfigure(encoding='utf8')
    main()
