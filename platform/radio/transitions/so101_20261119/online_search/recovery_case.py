"""Exercise one owned gNB outage with the UE running continuously and no robot application."""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
HERE=Path(__file__).resolve().parent
WORK=HERE.parents[1]
sys.path.insert(0,str(WORK))
from so101_radio_profile import CURRENT_PROFILE,TARGETED_BASE,IDLE_PROFILE,AL8_PROFILE,command,select

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case');parser.add_argument('--dry-run',action='store_true')
    parser.add_argument('--profile',choices=[TARGETED_BASE,IDLE_PROFILE,AL8_PROFILE],default=CURRENT_PROFILE);args=parser.parse_args()
    assert re.fullmatch(r'rfblind_recover\d\d',args.case)
    profile=select(args.profile)
    cmd=command(args.case,20,args.profile)
    assert cmd.count('--direction')==1 and cmd[cmd.index('--direction')+1]=='ul'
    cmd[cmd.index('--direction')+1]='dl'
    i=cmd.index('--radio-options')
    cmd[i:i]=['--recovery-cycles','1','--outage-seconds','30']
    assert '--so101-application' not in cmd
    if args.dry_run:print(json.dumps({'rf_started':False,'profile_sha256':profile['sha256'],'command':cmd}));sys.exit(0)
    assert not (WORK/'evidence'/(args.case+'-control')).exists()
    sys.exit(subprocess.call(cmd,cwd=WORK))
