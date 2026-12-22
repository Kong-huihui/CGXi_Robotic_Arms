from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/dpdkrf_lib.c';s=p.read_text()
anchor='''		*pCtrl = FRAME_TYPE_CTRL;
		rte_memcpy(pData, buf[0], SAMPLE_PER_PACKAGE * 4);'''
assert anchor in s
s=s.replace(anchor,'''		*pCtrl = FRAME_TYPE_CTRL;
        /* Control messages are smaller than an IQ packet; never read beyond
         * the message into later queue entries or unrelated process memory. */
        extern unsigned dpdk_control_message_size(void);
        unsigned control_size = dpdk_control_message_size();
        if (control_size > SAMPLE_PER_PACKAGE * 4) rte_exit(EXIT_FAILURE, "Control message too large\\n");
        memset(pData, 0, SAMPLE_PER_PACKAGE * 4);
        rte_memcpy(pData, buf[0], control_size);''')
p.write_text(s)
p=r/'driver-source/drv_if.c';s=p.read_text()
s=s.replace('} PC_MSG_SET_HW;','} PC_MSG_SET_HW;\n\nunsigned dpdk_control_message_size(void) { return sizeof(PC_MSG_SET_HW); }')
p.write_text(s)
print('Zero control frame padding; copy only actual control message size')
