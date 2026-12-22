from pathlib import Path
r=Path(__file__).resolve().parents[1]
p=r/'driver-source/dpdkrf_lib.c';s=p.read_text()
anchor='int dpdk_mainloop(__attribute__((unused)) void *arg)\n{'
assert anchor in s and 'DPDKRF_PACKET_LEAD' not in s
s=s.replace(anchor,anchor+'''
    unsigned packet_lead = 64;
    const char *lead_env = getenv("DPDKRF_PACKET_LEAD");
    if (lead_env) {
        char *end;
        unsigned long n = strtoul(lead_env, &end, 10);
        if (!*lead_env || *end || n < 64 || n > 1024 || n % 8)
            rte_exit(EXIT_FAILURE, "Invalid DPDKRF_PACKET_LEAD\\n");
        packet_lead = n;
    }
    printf("DPDKRF packet lead = %u (%g us)\\n", packet_lead, packet_lead/8.0*2048/122.88);
''')
assert 'uint64_t txSeqN = rxSeqN + 64;' in s
s=s.replace('uint64_t txSeqN = rxSeqN + 64;','uint64_t txSeqN = rxSeqN + packet_lead;')
p.write_text(s)
