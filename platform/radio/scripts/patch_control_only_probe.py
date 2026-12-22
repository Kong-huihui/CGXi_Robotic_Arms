from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/dpdkrf_lib.c';s=p.read_text()
assert 'DPDKRF_CONTROL_ONLY' not in s
s=s.replace('    unsigned packet_lead = 64;','    const int control_only = getenv("DPDKRF_CONTROL_ONLY") != NULL;\n    unsigned packet_lead = 64;')
s=s.replace('txp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);','if (!control_only) txp[num_tx] = dpdk_dataPack(host, pBufTx, 0, txSeqN);')
anchor='''						num_tx++;
					}
					else if (frameType == FRAME_TYPE_CTRL)'''
assert anchor in s
s=s.replace(anchor,anchor.replace('num_tx++;','if (!control_only) num_tx++;'))
p.write_text(s)
print('Added explicit control-only diagnostic mode, no IQ packets transmitted')
