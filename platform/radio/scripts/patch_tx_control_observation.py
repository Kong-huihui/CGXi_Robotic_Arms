from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/drv_if.c';s=p.read_text()
assert 'dpdk_debug_tx_control' not in s
s+='''
void dpdk_debug_tx_control(const void *data) {
    const PC_MSG_SET_HW *p=data;
    printf("TX_CONTROL req=%d header=%x tail=%x enable=%u reboot=%x txfreq=%ld rxfreq=%ld txatt=%x rxgain=%x\\n",
           p->reqId,p->header,p->tail,p->writeEnable,p->rebootHw,p->txFreq,p->rxFreq,p->txAtt_dB[0],p->rxGain_dB[0]);
}
'''
p.write_text(s)
p=r/'driver-source/dpdkrf_lib.c';s=p.read_text()
anchor='        rte_memcpy(pData, buf[0], control_size);'
assert anchor in s
s=s.replace(anchor,anchor+'''
        if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
            extern void dpdk_debug_tx_control(const void *);
            dpdk_debug_tx_control(pData);
        }
''')
p.write_text(s)
