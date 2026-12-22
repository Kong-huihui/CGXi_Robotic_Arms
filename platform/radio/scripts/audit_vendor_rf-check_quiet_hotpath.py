"""Generate tests using the real header and both actual writer functions."""
from pathlib import Path

w = Path(__file__).resolve().parents[1]
header = (w / 'vendor_rf_quiet_hotpath.h').read_text(encoding='utf-8')
old = (w / 'audit_vendor_rf/gnb_oaiif.c').read_text(encoding='utf-8')
new = (w / 'audit_vendor_rf/quiet_hotpath_preview/oai_if.c').read_text(encoding='utf-8')
def writer(source, name):
    first = source.index('int32_t trx_dpdkrf_write(')
    last = source.index('void trx_dpdkrf_gainRx', first)
    return source[first:last].replace('trx_dpdkrf_write(', name + '(', 1)

test = r'''
#define _GNU_SOURCE
#define DPDKRF_QUIET_HOTPATH_DEFINE
__HEADER__
#include <assert.h>
#include <pthread.h>
#include <stdarg.h>

static unsigned checks, printed;
static int fake_printf(const char *format,...) { (void)format; ++printed; return 0; }
#define printf fake_printf
#define SAMPLE_PER_PACKAGE 2048
static uint64_t slot0_timestamp = 12800000;
static int g_frame_samples_num=128,g_slot_samples_num=64,gloopBackDataDelay=93;
static int32_t gDpdkBufTx[8][192];
static int64_t lastFrameIdxTx[2]={0,0},txtime_late;
static int txlate_cnt,txlate_cnt1;
#pragma GCC diagnostic push
#pragma GCC diagnostic ignored "-Wunused-variable"
__OLD_WRITER__
__NEW_WRITER__
#pragma GCC diagnostic pop
#undef printf

static void reset_counts(void) {
    for(unsigned i=0;i<DPDKRF_HOT_ERROR_COUNT;i++) {
        atomic_store(&dpdkrf_hot_errors[i].events,0);
        atomic_store(&dpdkrf_hot_errors[i].units,0);
    }
}
static void *thread_errors(void *unused) {
    (void)unused;
    unsigned allowed=0;
    for(unsigned i=0;i<100000;i++)
        allowed += dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,1,0);
    return (void *)(uintptr_t)allowed;
}
int main(int argc,char **argv) {
    int enabled=argc==1 || strcmp(argv[1],"off");
    if(enabled) setenv("DPDKRF_QUIET_HOTPATH","1",1);
    else unsetenv("DPDKRF_QUIET_HOTPATH");
    unsetenv("DPDKRF_IQ_DIAGNOSTICS");
    dpdkrf_quiet_hotpath_configure();
    assert(dpdkrf_quiet_hotpath_enabled==enabled);
    unsigned allowed[DPDKRF_HOT_ERROR_COUNT]={0};
    /* Exact legacy shared print budget:30 SN+20type+10burst per reset. */
    for(unsigned epoch=0;epoch<100;epoch++) {
        int cntErr=0;
        for(unsigned i=0;i<30;i++) allowed[0]+=dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++)<40,0);
        for(unsigned i=0;i<20;i++) allowed[1]+=dpdkrf_hot_error_allow(DPDKRF_HOT_RX_FRAME_TYPE,cntErr++<40,0);
        for(unsigned i=0;i<10;i++) allowed[2]+=dpdkrf_hot_error_allow(DPDKRF_HOT_TX_BURST_SHORT,(cntErr++)<40,i+1);
        assert(cntErr==60);checks++;
    }
    assert(allowed[0]==(enabled?8:3000));
    assert(allowed[1]==(enabled?8:1000));
    assert(allowed[2]==(enabled?8:0));
    assert(atomic_load(&dpdkrf_hot_errors[0].events)==(enabled?3000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[1].events)==(enabled?2000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[2].events)==(enabled?1000U:0U));
    assert(atomic_load(&dpdkrf_hot_errors[2].units)==(enabled?5500U:0U));checks+=7;
    /* Original startup budget40 is preserved, but quiet has independent cap. */
    int cntErr=40;
    for(unsigned i=0;i<50;i++) (void)dpdkrf_hot_error_allow(DPDKRF_HOT_RX_SN,(cntErr++)<40,0);
    assert(cntErr==90);checks++;

    int32_t input[2][64];
    for(unsigned i=0;i<2;i++) for(unsigned j=0;j<64;j++) input[i][j]=(int32_t)(100*i+j);
    uint8_t *buffers[]={(uint8_t *)input[0],(uint8_t *)input[1]};
    int32_t expected[8][192];
    const int offsets[]={-1,0,1,92,93,94,93+128-10,93+128,93+256,93+257};
    for(unsigned repetition=0;repetition<20;repetition++)
    for(unsigned i=0;i<sizeof(offsets)/sizeof(offsets[0]);i++) {
        memset(gDpdkBufTx,0xa5,sizeof(gDpdkBufTx));
        printed=0;txlate_cnt=txlate_cnt1=0;
        int oldret=original_writer(buffers,15,slot0_timestamp+offsets[i],2);
        unsigned oldprints=printed;
        memcpy(expected,gDpdkBufTx,sizeof(expected));
        memset(gDpdkBufTx,0xa5,sizeof(gDpdkBufTx));
        printed=0;txlate_cnt=txlate_cnt1=0;
        int newret=patched_writer(buffers,15,slot0_timestamp+offsets[i],2);
        assert(newret==oldret);
        assert(!memcmp(gDpdkBufTx,expected,sizeof(expected)));
        if(!enabled) assert(printed==oldprints);
        checks+=enabled?2:3;
    }
    if(enabled) {
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_TX_TIMESTAMP].events)==20);
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_TX_BOUNDS].events)==100);
        checks+=2;
        reset_counts();
        pthread_t threads[4];unsigned total_allowed=0;
        for(unsigned i=0;i<4;i++) assert(!pthread_create(&threads[i],NULL,thread_errors,NULL));
        for(unsigned i=0;i<4;i++) {void *result;assert(!pthread_join(threads[i],&result));total_allowed+=(unsigned)(uintptr_t)result;}
        assert(total_allowed==8);
        assert(atomic_load(&dpdkrf_hot_errors[DPDKRF_HOT_RX_SN].events)==400000);checks+=2;
    }
    printf("PASS quiet hotpath: enabled=%d checks=%u, reset-budget, exact error units, writer return/IQ equivalence, concurrency\n",enabled,checks);
    return 0;
}
'''.replace('__HEADER__', header).replace('__OLD_WRITER__', writer(old, 'original_writer')).replace('__NEW_WRITER__', writer(new, 'patched_writer'))
output = w / 'audit_vendor_rf/quiet_hotpath_test.c'
output.write_text(test, encoding='utf-8')
print(output)
