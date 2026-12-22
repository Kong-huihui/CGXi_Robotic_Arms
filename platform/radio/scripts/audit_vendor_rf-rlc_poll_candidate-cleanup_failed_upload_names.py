"""Remove only the two exact empty literal-backslash names from failed staging.
No recursive operation, wildcard, source/build directory or RF operation.
"""
import json
from pathlib import Path
import stat
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from remote_ops import connect
bad_directory=r'\home\yuzhuo\fix_oran\hardware_migration_20261113\rlc-poll-highest-v2-delivery'
bad_file=bad_directory+r'\nr_rlc_entity_am.c'
c=connect('gnb')
try:
 s=c.open_sftp();base=s.normalize('.')
 if base!='/home/yuzhuo':raise RuntimeError('Unexpected remote home; stop')
 f=base+'/'+bad_file;d=base+'/'+bad_directory
 fs=s.lstat(f);ds=s.lstat(d)
 assert stat.S_ISREG(fs.st_mode) and fs.st_size==0 and stat.S_ISDIR(ds.st_mode)
 assert s.listdir(d)==[]
 s.remove(f);s.rmdir(d);s.close()
 print(json.dumps({'removed_exact_empty_failed_upload_names':2,'original_tree_changed':False}))
finally:c.close()
