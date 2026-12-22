from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/drv_if.c'
original=p.read_bytes()
s=original.decode().replace('\r\n','\n').replace('\r','')
assert 'CTRL_RETRY' not in s
(r/'backup/drv_if.before-retry.c').write_bytes(original)
anchor='''                if ((waitCnt % 1000) == 0)
                printf( "ctrl msg waiting, waitCnt = %d, send cnt=%d,%d; recv cnt %d, be patient \\r\\n", waitCnt, gCtrlSendCnt, sendCnt, gCtrlRecvCnt);'''
assert anchor in s
s=s.replace(anchor,'''                if ((waitCnt % 1000) == 0 && waitCnt <= 5000) {
                    PC_MSG_SET_HW *pending = &gDpdkCtrl[gCtrlRecvCnt % 128];
                    printf("CTRL_RETRY req=%d attempt=%d\\n", pending->reqId, waitCnt/1000);
                    return pending;
                }
                if (waitCnt == 6000) printf("CTRL_TIMEOUT req=%d\\n",gDpdkCtrl[gCtrlRecvCnt % 128].reqId);''')
anchor='''    memcpy(&gDpdkCtrlRx[gCtrlRecvCnt % 128], pData, sizeof(PC_MSG_SET_HW));
    gCtrlRecvCnt++;'''
assert anchor in s
s=s.replace(anchor,'''    PC_MSG_SET_HW *ack = (PC_MSG_SET_HW *)pData;
    int expected = gDpdkCtrl[gCtrlRecvCnt % 128].reqId;
    printf("CTRL_ACK req=%d expected=%d header=%x tail=%x cmd=%x\\n",ack->reqId,expected,ack->header,ack->tail,ack->cmd);
    if (gCtrlRecvCnt >= gCtrlSendCnt || ack->reqId != expected || ack->header != CTRL_MSG_HEADER || ack->tail != CTRL_MSG_TAIL || ack->cmd != CTRL_MSG_ID_SET_HW) return;
    memcpy(&gDpdkCtrlRx[gCtrlRecvCnt % 128], pData, sizeof(PC_MSG_SET_HW));
    gCtrlRecvCnt++;''')
p.write_text(s)
print('Added bounded retries and matching control acknowledgement checks')
