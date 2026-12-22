"""Build a standalone test of the real diagnostic header, without DPDK/RF."""
from pathlib import Path

workspace = Path(__file__).resolve().parents[1]
header = (workspace / 'vendor_rf_ue_rx_generation.h').read_text()
test = r'''
#define _GNU_SOURCE
#define DPDKRF_UE_RXGEN_DEFINE
__HEADER__
#include <assert.h>

static unsigned checks;
static ue_rxgen_read_window window;

static void reset_tags(void) {
    for(unsigned i=0;i<UE_RXGEN_SLOTS;i++) {
        atomic_store(&ue_rxgen_tags[i].version,0);
        atomic_store(&ue_rxgen_tags[i].q_plus_one,0);
    }
}
static void publish(uint64_t q) {
    ue_rxgen_packet_begin(q,(q%UE_RXGEN_SLOTS)*UE_RXGEN_PACKET,
                          UE_RXGEN_PACKET,UE_RXGEN_SLOTS,UE_RXGEN_FRAME);
    /* Actual RX memcpy would be bracketed here; this tests provenance only. */
    ue_rxgen_packet_end(q);
}
static void expect(uint64_t q,ue_rxgen_snapshot before,enum ue_rxgen_category category) {
    assert(ue_rxgen_classify(q,before,ue_rxgen_take_snapshot(q))==category);
    checks++;
}
int main(int argc,char **argv) {
    if(argc>1) {
        setenv("DPDKRF_UE_RX_GENERATION_DIAG","1",1);
        if(!strcmp(argv[1],"badchannels")) ue_rxgen_configure(1,2,1,0,UE_RXGEN_FRAME,960);
        else if(!strcmp(argv[1],"badrate")) ue_rxgen_configure(1,1,2,0,UE_RXGEN_FRAME,960);
        else {
            ue_rxgen_configure(1,1,1,0,UE_RXGEN_FRAME,960);
            if(!strcmp(argv[1],"badcc")) ue_rxgen_read_begin(&window,0,0,960,2);
            else if(!strcmp(argv[1],"badmapping")) ue_rxgen_read_begin(&window,0,1,960,1);
            else if(!strcmp(argv[1],"badpacket")) ue_rxgen_packet_begin(1,0,960,1280,UE_RXGEN_FRAME);
            else if(!strcmp(argv[1],"doubleproducer")) {
                ue_rxgen_packet_begin(1,960,960,1280,UE_RXGEN_FRAME);
                ue_rxgen_packet_begin(1,960,960,1280,UE_RXGEN_FRAME);
            } else abort();
        }
        return 99;
    }
    unsetenv("DPDKRF_UE_RX_GENERATION_DIAG");
    ue_rxgen_configure(8,8,99,99,1,1);
    assert(!ue_rxgen_enabled);
    ue_rxgen_packet_begin(UINT64_MAX,99,99,99,99);
    ue_rxgen_packet_end(UINT64_MAX);
    ue_rxgen_read_begin(NULL,UINT64_MAX,99,99,99);
    ue_rxgen_read_end(NULL);
    checks++;
    setenv("DPDKRF_UE_RX_GENERATION_DIAG","1",1);
    ue_rxgen_configure(1,1,1,0,UE_RXGEN_FRAME,UE_RXGEN_PACKET);
    uint64_t q=UINT64_C(4000000000100);
    ue_rxgen_snapshot before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_MISSING);
    publish(q);
    before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_FRESH);
    publish(q); /* Same absolute q again: version must catch label ABA. */
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    expect(q+UE_RXGEN_SLOTS,before,UE_RXGEN_STALE);
    expect(q-UE_RXGEN_SLOTS,before,UE_RXGEN_FUTURE);
    ue_rxgen_packet_begin(q,(q%UE_RXGEN_SLOTS)*960,960,1280,UE_RXGEN_FRAME);
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    expect(q,before,UE_RXGEN_WRITING);
    ue_rxgen_packet_end(q);
    expect(q,before,UE_RXGEN_CHANGED);
    before=ue_rxgen_take_snapshot(q);
    ue_rxgen_snapshot torn=before;
    torn.first_version-=2;
    expect(q,torn,UE_RXGEN_CHANGED);

    const unsigned offsets[]={0,1,239,959,960,61439,61440,UE_RXGEN_FRAME-961,
                              UE_RXGEN_FRAME-960,UE_RXGEN_FRAME-1};
    const unsigned sizes[]={1,239,959,960,961,61440,61443,UE_RXGEN_FRAME};
    const uint64_t frames[]={0,1,2965600,UINT64_C(200000000000)};
    for(unsigned f=0;f<sizeof(frames)/sizeof(frames[0]);f++)
    for(unsigned o=0;o<sizeof(offsets)/sizeof(offsets[0]);o++)
    for(unsigned n=0;n<sizeof(sizes)/sizeof(sizes[0]);n++) {
        reset_tags();
        uint64_t t=frames[f]*UE_RXGEN_FRAME+offsets[o];
        uint64_t first=t/960,last=(t+sizes[n]-1)/960;
        for(uint64_t packet=first;packet<=last;packet++) publish(packet);
        ue_rxgen_read_begin(&window,t,offsets[o],sizes[n],1);
        assert(window.count==last-first+1);
        assert(window.count<=UE_RXGEN_MAX_OBSERVATIONS);
        for(unsigned i=0;i<window.count;i++) {
            uint64_t expected=first+i;
            enum ue_rxgen_category want=(window.count==UE_RXGEN_MAX_OBSERVATIONS && i==0)
                                        ? UE_RXGEN_FUTURE : UE_RXGEN_FRESH;
            expect(expected,window.before[i],want);
        }
        ue_rxgen_read_end(&window);
        checks++;
    }
    /* Exercise reporting and the detail lifetime cap with a persistent gap. */
    reset_tags();
    for(unsigned i=0;i<2000;i++) {
        ue_rxgen_read_begin(&window,0,0,1,1);
        ue_rxgen_read_end(&window);
    }
    printf("PASS UE RX provenance: %u checks; duplicate ABA, writing, wrap, large q, full-frame overlap, default off\n",checks);
    return 0;
}
'''.replace('__HEADER__', header)
path = workspace / 'audit_vendor_rf/ue_rx_generation_test.c'
path.write_text(test, encoding='utf-8')
print(path)
