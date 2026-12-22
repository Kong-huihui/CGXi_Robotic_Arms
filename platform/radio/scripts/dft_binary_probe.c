/* Offline comparison of existing OAI FFT libraries; never opens radio hardware. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
/* OAI logging/tracer symbols: numerical paths must not call the fail-fast stubs. */
void *g_log, *T_active, *T_cache, *T_freelist_head;
int T_stdout;
void logRecord_mt(void) { abort(); }
void exit_function(void) { abort(); }
void write_file_matlab(void) { abort(); }
typedef void (*transform)(int16_t *,int16_t *,unsigned char);
static uint64_t hash(const int16_t *v, size_t n) {
  uint64_t h=14695981039346656037ULL;
  const unsigned char *p=(const unsigned char *)v;
  for(size_t i=0;i<n*2;i++) { h^=p[i]; h*=1099511628211ULL; }
  return h;
}
int main(int argc,char **argv) {
  if(argc!=2) return 2;
  void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
  if(!lib) { fprintf(stderr,"%s\n",dlerror()); return 3; }
  int (*init)(void)=dlsym(lib,"dfts_autoinit");
  transform idft=dlsym(lib,"idft4096"), dft=dlsym(lib,"dft4096");
  if(!init || !idft || !dft) return 4;
  init();
  int16_t *x,*y,*z;
  if(posix_memalign((void**)&x,64,16384) || posix_memalign((void**)&y,64,16384) || posix_memalign((void**)&z,64,16384)) return 5;
  for(int mode=0;mode<4;mode++) {
    memset(x,0,16384);memset(y,0,16384);memset(z,0,16384);
    int active=mode<2?127:3276,amp=(mode%2)?1642:519;
    uint32_t seed=1;
    for(int k=0;k<active;k++) for(int j=0;j<2;j++) {
      seed=seed*1664525U+1013904223U;
      x[2*((k+2458)%4096)+j]=(seed>>31)?amp:-amp;
    }
    idft(x,y,1);dft(y,z,1);
    double power=0,error=0;int peak=0;
    for(int i=0;i<8192;i++) { power+=(double)y[i]*y[i]; error+=(double)(z[i]-x[i])*(z[i]-x[i]); if(abs(y[i])>peak) peak=abs(y[i]); }
    printf("{\"active\":%d,\"amp\":%d,\"idft_fnv64\":\"%016lx\",\"roundtrip_fnv64\":\"%016lx\",\"rms\":%.9f,\"peak\":%d,\"roundtrip_rmse\":%.9f}\n",active,amp,hash(y,8192),hash(z,8192),sqrt(power/8192),peak,sqrt(error/8192));
  }
  free(x);free(y);free(z);dlclose(lib);return 0;
}
