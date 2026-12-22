"""Stage a finalized private bundle on idle supplier and run both decoders.

Default is local validation/plan only. --execute uses vendor_gnb only, creates
a new0700 scratch directory, serially runs fixed adapters, and downloads JSON
aggregates to a new local private output. Never connects ownUE or starts RF.
"""
from pathlib import Path
import argparse,hashlib,json,re,shlex,sys
from batch_replay import checked_bundle
HERE=Path(__file__).resolve().parent;ROOT=HERE.parents[2]
SCRIPTS=('metadata.py','run_replay.py','batch_replay.py','analyze_llr.py')

def stage_and_replay(capture,output,execute=False,original_adapters=False):
    regpath=HERE/('offline-registry.json' if original_adapters else 'offline-diagnostics-registry.json')
    bundle=checked_bundle(capture,regpath);registered=json.loads(regpath.read_text())
    proof=json.loads((HERE/'offline-preflight-20261116.json').read_text())
    stats=json.loads((HERE/'offline-diagnostics-build.json').read_text())
    assets={name:{'adapter':proof['adapters'][name]['adapter_path'] if original_adapters else stats['stage']+'/adapter-'+name,
                  'library':proof['adapters'][name]['library_path']} for name in ('own','vendor')}
    plan={'mode':'local_plan_no_SSH','records':len(bundle['records']),'maximum_serial_replays':4*len(bundle['records']),
      'selection_assessment':bundle['selection_assessment'],'decoder_registry_sha256':hashlib.sha256(regpath.read_bytes()).hexdigest(),
      'assets':assets,'role':'vendor_gnb','owned_host_connection':False,'RF':False}
    if not execute:return plan
    output=Path(output)
    if output.exists():raise ValueError('Output already exists')
    sys.path.insert(0,str(ROOT));from remote_ops import connect
    client=connect('vendor_gnb');transfers=[];receipt={**plan,'mode':'execution_started'}
    try:
        _,o,e=client.exec_command('mktemp -d /tmp/oai-private-llr-run.XXXXXX',timeout=15);scratch=o.read().decode().strip()
        if o.channel.recv_exit_status()!=0 or not scratch.startswith('/tmp/oai-private-llr-run.'):raise RuntimeError('Failed private replay scratch allocation')
        receipt['remote_private_scratch']=scratch
        with client.open_sftp() as s:
            s.mkdir(scratch+'/capture',0o700)
            files=[(HERE/name,scratch+'/'+name) for name in SCRIPTS]+[(regpath,scratch+'/registry.json')]
            for p in Path(capture).iterdir():
                if re.fullmatch(r'(summary|provenance)\.json|record-\d{3}(\.raw)?\.json|record-\d{3}\.llr16',p.name):files.append((p,scratch+'/capture/'+p.name))
            for local,remote in files:
                if local.is_symlink() or not local.is_file():raise ValueError('Unexpected staging source')
                s.put(str(local),remote);s.chmod(remote,0o600)
                transfers.append({'relative':remote.removeprefix(scratch+'/'),'sha256':hashlib.sha256(local.read_bytes()).hexdigest(),'bytes':local.stat().st_size})
        arguments=['nice','-n','19','taskset','-c','2','python3',scratch+'/batch_replay.py',scratch+'/capture','--registry',scratch+'/registry.json',
          '--own-adapter',assets['own']['adapter'],'--own-library',assets['own']['library'],
          '--vendor-adapter',assets['vendor']['adapter'],'--vendor-library',assets['vendor']['library'],
          '--execute','--independent-on-failure','--output-dir',scratch+'/results']
        # Per-decoder process timeout remains15s; outer bound includes at most48
        # decodes plus bounded aggregate statistics, upload and result parsing.
        _,o,e=client.exec_command(shlex.join(arguments),timeout=850);text=o.read().decode();errors=e.read().decode();rc=o.channel.recv_exit_status()
        receipt.update(exit=rc,stderr=errors[-4000:],transfers=transfers,command=arguments)
        output.mkdir(mode=0o700,parents=False,exist_ok=False)
        if rc:receipt.update(mode='failed_private_replay',stdout=text[-4000:])
        else:
            receipt.update(mode='complete_private_replay',summary=json.loads(text))
            with client.open_sftp() as s:
                for item in s.listdir_attr(scratch+'/results'):
                    name=item.filename
                    if not re.fullmatch(r'comparison\.json|record-\d{3}-(input-statistics|own-shared|vendor-shared|own-independent|vendor-independent)\.json',name):raise ValueError('Unexpected replay output')
                    if not 0<item.st_size<=2000000:raise ValueError('Unexpected result length')
                    s.get(scratch+'/results/'+name,str(output/name));(output/name).chmod(0o600)
            receipt['comparison_sha256']=hashlib.sha256((output/'comparison.json').read_bytes()).hexdigest()
        (output/'replay-transfer.json').write_text(json.dumps(receipt,indent=2)+'\n');(output/'replay-transfer.json').chmod(0o600)
        if rc:raise RuntimeError('Replay failed; private receipt preserved at '+str(output))
        return {key:receipt[key] for key in ('mode','remote_private_scratch','summary','comparison_sha256')}
    finally:client.close()

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('capture',type=Path);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true');p.add_argument('--original-adapters',action='store_true');a=p.parse_args()
    print(json.dumps(stage_and_replay(a.capture,a.output,a.execute,a.original_adapters),indent=2))
