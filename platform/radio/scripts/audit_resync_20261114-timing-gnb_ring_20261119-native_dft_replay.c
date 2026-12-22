/* Offline only: replay raw recorded symbols through the installed OAI FFT.
 * No radio devices, protocol decode, CRC overrides, or transmission. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
void *g_log,*T_active,*T_cache,*T_freelist_head;
int T_stdout;
void logRecord_mt(void){abort();}
void exit_function(void){abort();}
void write_file_matlab(void){abort();}
typedef void (*transform)(int16_t*,int16_t*,unsigned char);
int main(int argc,char **argv){
  if(argc!=4)return 2;
  void *lib=dlopen(argv[1],RTLD_NOW|RTLD_LOCAL);
  if(!lib){fprintf(stderr,"%s\n",dlerror());return 3;}
  int(*init)(void)=dlsym(lib,"dfts_autoinit");
  transform dft=dlsym(lib,"dft4096");
  if(!init||!dft)return 4;
  init();
  FILE *in=fopen(argv[2],"rb"),*out=fopen(argv[3],"wb");
  int16_t *raw,*x,*y;
  if(!in||!out)return 5;
  if(posix_memalign((void**)&raw,64,16384)||posix_memalign((void**)&x,64,16384)||posix_memalign((void**)&y,64,16384))return 6;
  size_t n;unsigned blocks=0;
  while((n=fread(raw,2,8192,in))){
    if(n!=8192)return 7;
    for(int shift=0;shift<=4;shift++){
      for(int j=0;j<8192;j++){
        int v=(int)raw[j]*(1<<shift);
        if(v>32767||v< -32768)return 8;
        x[j]=(int16_t)v;
      }
      memset(y,0,16384);dft(x,y,1);
      if(fwrite(y,2,8192,out)!=8192)return 9;
    }
    blocks++;
  }
  if(ferror(in)||fclose(out))return 10;
  fclose(in);free(raw);free(x);free(y);dlclose(lib);
  printf("blocks=%u gains=1,2,4,8,16\n",blocks);
  return 0;
}
