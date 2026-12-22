#include <stdio.h>
#include <time.h>
#include "blind_ssb.h"
int main(int argc,char **argv)
{
  if (argc!=3) return 2;
  FILE *in=fopen(argv[1],"rb"), *out=fopen(argv[2],"wb");
  if (!in || !out) return 3;
  const int frame=1228800;
  int16_t *iq=malloc((size_t)frame*4);
  if (!iq) return 4;
  int f=0;
  while (fread(iq,4,frame,in)==(size_t)frame) {
    bs_candidate c[BS_CAND];
    clock_t t=clock();
    int count=bs_search(iq,frame,3946,3350820000.,c);
    printf("%d %d %.1f\n",f++,count,(clock()-t)*1000./CLOCKS_PER_SEC);
    for (int i=0;i<count;i++) {
      printf("%d %d %d %d %.5f %.5f\n",c[i].pci,c[i].ibar,c[i].pos,c[i].cfo,c[i].sss,c[i].dmrs);
      if (fwrite(c[i].llr,sizeof(int16_t),BS_E,out)!=BS_E) return 5;
    }
  }
  free(iq);fclose(in);return fclose(out);
}
