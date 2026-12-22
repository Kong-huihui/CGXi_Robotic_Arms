from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/dpdkrf_lib.c';s=p.read_text()
assert 'RX_PACKET_META' not in s
anchor='\t\t\t\t\tuint32_t frameType = pBase[7] & 0xffffffff;'
assert anchor in s
s=s.replace(anchor,anchor+'''
                    if (getenv("DPDKRF_PACKET_DIAGNOSTICS")) {
                        static unsigned diag_bad,diag_ctrl;
                        if ((frameType == FRAME_TYPE_CTRL && diag_ctrl++ < 12) ||
                            (frameType != FRAME_TYPE_DATA && frameType != FRAME_TYPE_CTRL && diag_bad++ < 12)) {
                            printf("RX_PACKET_META type=%x len=%u data_len=%u segments=%u flags=%lx head=%lx,%lx,%lx,%lx,%lx,%lx,%lx,%lx\\n",
                                   frameType,rxp[i]->pkt_len,rxp[i]->data_len,rxp[i]->nb_segs,rxp[i]->ol_flags,
                                   pBase[0],pBase[1],pBase[2],pBase[3],pBase[4],pBase[5],pBase[6],pBase[7]);
                        }
                    }
''')
p.write_text(s)
print('Added bounded packet metadata inspection')
