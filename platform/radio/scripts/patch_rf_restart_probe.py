from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/drv_if.c';s=p.read_text()
assert 'migration_request_rf_restart' not in s
anchor='''                if ((waitCnt % 1000) == 0 && waitCnt <= 5000) {'''
assert anchor in s
s=s.replace(anchor,'''                if (gDpdkCtrl[gCtrlRecvCnt % 128].rebootHw == 0x69542918) return NULL;
'''+anchor)
s+='''
/* Explicit diagnostic entry only; never invoked by ordinary radio startup.
 * No retry of a reboot request, no saveDefault, and no flash/upgrade command. */
int migration_request_rf_restart(void) {
    if (gCtrlRecvCnt != gCtrlSendCnt) return -1;
    if (gHwSetting.boardId != 4 || gHwSetting.hwVersion != 82605) return -2;
    PC_MSG_SET_HW *pp = ctrl_msgInit();
    pp->rebootHw = 0x69542918;
    return ctrl_msgSend(pp,0);
}
'''
p.write_text(s)
