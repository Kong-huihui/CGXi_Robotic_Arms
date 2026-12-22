import argparse
from remote_ops import connect
p = argparse.ArgumentParser()
p.add_argument('host')
p.add_argument('local')
p.add_argument('remote')
a = p.parse_args()
c = connect(a.host)
try:
    with c.open_sftp() as s:
        s.put(a.local, a.remote)
    print('Uploaded', a.remote)
finally:
    c.close()
