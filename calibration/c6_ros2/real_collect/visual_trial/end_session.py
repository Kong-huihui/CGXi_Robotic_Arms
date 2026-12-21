import ctypes as ct,time,json
from read_pose import connection,check
from feedback import Feedback
from pico_stream import PathRunMsg
with connection() as (sdk,h):
    f=Feedback(sdk,h)
    s=f.status()
    msg=PathRunMsg(-1,-1)
    sdk.cr_path_currentRunStatus_get.argtypes=[ct.c_int,ct.POINTER(PathRunMsg)]
    check(sdk.cr_path_currentRunStatus_get,h,ct.byref(msg))
    print('before',s['mode'],s['moving'],s['queue'],msg.pathrunstatus,msg.pointIndex,flush=True)
    if s['mode']==100 and s['moving']==1 and s['queue']==0 and msg.pathrunstatus==0 and msg.pointIndex==-1:
        sdk.cr_moveControl.argtypes=[ct.c_int,ct.c_int]
        check(sdk.cr_moveControl,h,0)
        print('DecStop sent',flush=True)
    time.sleep(.4)
    s=f.status()
    print('after',s['mode'],s['moving'],s['queue'])
