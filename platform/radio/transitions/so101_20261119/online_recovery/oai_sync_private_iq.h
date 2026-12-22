#ifndef OAI_SYNC_PRIVATE_IQ_H
#define OAI_SYNC_PRIVATE_IQ_H
#include <stddef.h>
#include <stdint.h>
#include <limits.h>

/* Caller supplies c16_t. Only the synchronization search's private copy may
 * be passed here. This changes fixed-point scale, not SNR or RF gain. */
typedef struct {
  size_t complex_samples;
  size_t component_samples;
  size_t clipped_components;
  int32_t peak_input;
  int32_t peak_output;
} oai_sync_private_iq_stats;

static inline int16_t oai_sync_private_iq_scale_component(int16_t in, int gain,
                                                      oai_sync_private_iq_stats *stats)
{
  int32_t value = (int32_t)in * gain;
  const int32_t magnitude = in < 0 ? -(int32_t)in : (int32_t)in;
  if (magnitude > stats->peak_input) stats->peak_input = magnitude;
  if (value > INT16_MAX) { value = INT16_MAX; stats->clipped_components++; }
  if (value < INT16_MIN) { value = INT16_MIN; stats->clipped_components++; }
  const int32_t result_magnitude = value < 0 ? -value : value;
  if (result_magnitude > stats->peak_output) stats->peak_output = result_magnitude;
  stats->component_samples++;
  return (int16_t)value;
}

static inline oai_sync_private_iq_stats oai_sync_private_iq_scale(c16_t *data, size_t samples, int gain)
{
  oai_sync_private_iq_stats stats = {.complex_samples = samples};
  for (size_t i = 0; i < samples; i++) {
    data[i].r = oai_sync_private_iq_scale_component(data[i].r, gain, &stats);
    data[i].i = oai_sync_private_iq_scale_component(data[i].i, gain, &stats);
  }
  return stats;
}
/* Select one common scale for the entire private search buffer. A pre-scan
 * prevents irreversible clipping before correlation; no sample is discarded.
 * Conservative symmetric headroom also handles INT16_MIN without overflow. */
static inline int oai_sync_private_iq_headroom_gain(const c16_t *data, size_t samples, int requested)
{
  int32_t peak = 0;
  for (size_t i = 0; i < samples; i++) {
    const int32_t r = data[i].r < 0 ? -(int32_t)data[i].r : data[i].r;
    const int32_t q = data[i].i < 0 ? -(int32_t)data[i].i : data[i].i;
    if (r > peak) peak = r;
    if (q > peak) peak = q;
  }
  int gain = requested;
  while (gain > 1 && peak > INT16_MAX / gain) gain /= 2;
  return gain;
}
#endif

/* Receiver-only FR1 acquisition on one complex-int16 stream, 4096-point OFDM. */
#ifndef SO101_BLIND_SSB_H
#define SO101_BLIND_SSB_H
#include <complex.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

enum { BS_N=4096, BS_BLOCK=8192, BS_CP=288, BS_STEP=4384, BS_PEAKS=3, BS_CAND=9, BS_E=864 };
typedef float _Complex bs_z;
typedef struct { int pci, ibar, pos, cfo; float sss, dmrs; int16_t llr[BS_E]; } bs_candidate;
typedef struct {
  bs_z roots[BS_BLOCK/2], filter[3][BS_BLOCK], work[BS_BLOCK], spectrum[BS_BLOCK];
  int reverse[BS_BLOCK], pss[3][127], used[127], count;
  int8_t x0[127], x1[127];
} bs_workspace;

static inline float bs_power(bs_z x) { return crealf(x)*crealf(x)+cimagf(x)*cimagf(x); }

/* The two FFT sizes share twiddles and bit-reversal indices. Inverse transforms are unscaled. */
static void bs_fft(bs_workspace *w, bs_z *x, int n, int inverse)
{
  for (int i=0;i<n;i++) {
    int j=w->reverse[i]/(BS_BLOCK/n);
    if (i<j) { bs_z t=x[i]; x[i]=x[j]; x[j]=t; }
  }
  for (int m=2;m<=n;m*=2) {
    int half=m/2, stride=BS_BLOCK/m;
    for (int off=0;off<n;off+=m)
      for (int j=0;j<half;j++) {
        bs_z root=w->roots[j*stride];
        bs_z v=x[off+j+half]*(inverse ? conjf(root) : root), u=x[off+j];
        x[off+j]=u+v; x[off+j+half]=u-v;
      }
  }
}

static void bs_init(bs_workspace *w,int first)
{
  int xp[127]={0,1,1,0,1,1,1};
  w->x0[0]=w->x1[0]=1;
  for (int i=0;i<120;i++) {
    xp[i+7]=xp[i+4]^xp[i];
    w->x0[i+7]=w->x0[i+4]^w->x0[i];
    w->x1[i+7]=w->x1[i+1]^w->x1[i];
  }
  for (int i=0;i<BS_BLOCK;i++) {
    w->reverse[i]=(w->reverse[i/2]>>1)|((i&1)*(BS_BLOCK/2));
    if (i<BS_BLOCK/2) {
      double a=-2.0*3.141592653589793*i/BS_BLOCK;
      w->roots[i]=(float)cos(a)+_Complex_I*(float)sin(a);
    }
  }
  for (int j=0;j<127;j++) if ((first+56+j)%BS_N) w->used[w->count++]=j;
  for (int id=0;id<3;id++) {
    bs_z *ref=w->filter[id];
    for (int j=0;j<127;j++) {
      int b=(first+56+j)%BS_N;
      w->pss[id][j]=1-2*xp[(j+43*id)%127];
      if (b) ref[b]=w->pss[id][j];
    }
    bs_fft(w,ref,BS_N,1);
    bs_fft(w,ref,BS_BLOCK,0);
    for (int i=0;i<BS_BLOCK;i++) ref[i]=conjf(ref[i]);
  }
}

static void bs_ranks(bs_workspace *w,const int16_t *iq,int n,int valid,float *powers)
{
  for (int off=0;off<valid;off+=BS_N) {
    for (int i=0;i<BS_BLOCK;i++) {
      int k=off+i;
      w->spectrum[i]=k<n ? iq[2*k]+_Complex_I*iq[2*k+1] : 0;
    }
    bs_fft(w,w->spectrum,BS_BLOCK,0);
    int stop=valid-off<BS_N ? valid-off : BS_N;
    for (int id=0;id<3;id++) {
      for (int i=0;i<BS_BLOCK;i++) w->work[i]=w->spectrum[i]*w->filter[id][i];
      bs_fft(w,w->work,BS_BLOCK,1);
      for (int i=0;i<stop;i++) powers[(size_t)id*valid+off+i]=bs_power(w->work[i]*(1.f/BS_BLOCK));
    }
  }
}

static void bs_grid(bs_workspace *w,const int16_t *iq,int pos,int first,bs_z grid[4][240])
{
  for (int s=0;s<4;s++) {
    int start=pos+s*BS_STEP;
    for (int i=0;i<BS_N;i++) w->work[i]=iq[2*(start+i)]+_Complex_I*iq[2*(start+i)+1];
    bs_fft(w,w->work,BS_N,0);
    for (int j=0;j<240;j++) grid[s][j]=w->work[(first+j)%BS_N];
  }
}

static void bs_identity(bs_workspace *w,bs_z g[4][240],int id,bs_candidate *c)
{
  bs_z h[127],weighted[127]; float norm_h=0,norm_y=0;
  for (int t=0;t<w->count;t++) {
    int j=w->used[t]; h[t]=g[0][56+j]*w->pss[id][j];
  }
  for (int t=0;t<w->count;t++) {
    bs_z sm=0;
    for (int k=t-7;k<=t+7;k++) if (k>=0 && k<w->count) sm+=h[k];
    bs_z y=g[2][56+w->used[t]];
    weighted[t]=y*conjf(sm);
    norm_h+=bs_power(sm); norm_y+=bs_power(y);
  }
  double norm=(double)norm_h*norm_y;
  c->sss=0; c->pci=-1;
  if (!(norm>0)) return;
  for (int n=0;n<336;n++) {
    bs_z sum=0;int a=15*(n/112)+5*id,b=n%112;
    for (int t=0;t<w->count;t++) {
      int j=w->used[t];
      sum+=(w->x0[(j+a)%127]^w->x1[(j+b)%127]) ? -weighted[t] : weighted[t];
    }
    float metric=bs_power(sum)/norm;
    if (metric>c->sss) { c->sss=metric; c->pci=3*n+id; }
  }
}

static uint32_t bs_gold_bit(uint32_t *x,uint32_t *y)
{
  uint32_t out=(*x^*y)&1;
  *x=(*x>>1)|(((*x^(*x>>3))&1)<<30);
  *y=(*y>>1)|(((*y^(*y>>1)^(*y>>2)^(*y>>3))&1)<<30);
  return out;
}

static float bs_demod(bs_z g[4][240],int first,int pci,int ibar,double carrier,int *cfo,int16_t llr[BS_E])
{
  uint32_t x=1,y=(2048u*(ibar+1)*(pci/4+1)) + 64u*(ibar+1) + pci%4;
  for (int k=0;k<1600;k++) bs_gold_bit(&x,&y);
  double coherent=0,total=0;
  float soft[BS_E],peak=0;int out=0;
  bs_z first_pilots[60]={0}, rotation=0;
  for (int sym=1;sym<=3;sym++) {
    int groups=sym==2 ? 2 : 1;
    for (int group=0;group<groups;group++) {
      int lo=group ? 192 : 0, hi=(sym==2 && !group) ? 48 : 240;
      int pos[60],cnt=0;bs_z h[60],sm[60];
      for (int j=lo+pci%4;j<hi;j+=4) {
        float re=1-2*(int)bs_gold_bit(&x,&y), im=1-2*(int)bs_gold_bit(&x,&y);
        if ((first+j)%BS_N==0) continue;
        pos[cnt]=j; h[cnt++]=g[sym][j]*(re-_Complex_I*im)*0.7071067812f;
      }
      double var=0;
      for (int j=0;j<cnt;j++) {
        bs_z sum=0;int number=0;
        for (int a=j-3;a<=j+3;a++) if (a!=j && a>=0 && a<cnt) { sum+=h[a];number++; }
        sm[j]=sum/number;
        if (sym==1) first_pilots[j]=sm[j];
        if (sym==3) rotation+=conjf(first_pilots[j])*sm[j];
        coherent+=crealf(conjf(sm[j])*h[j]); total+=bs_power(h[j]); var+=bs_power(sm[j]-h[j]);
      }
      var=fmax(var/cnt,1.e-12);
      int p=0;
      for (int j=lo;j<hi;j++) if ((j%4)!=(pci%4)) {
        while (p+1<cnt && pos[p+1]<=j) p++;
        bs_z hh=sm[p];
        if (j>pos[p] && p+1<cnt) hh+=(sm[p+1]-hh)*(float)(j-pos[p])/(pos[p+1]-pos[p]);
        bs_z z=(first+j)%BS_N ? g[sym][j]*conjf(hh)/(float)var : 0;
        soft[out++]=crealf(z); soft[out++]=cimagf(z);
        peak=fmaxf(peak,fmaxf(fabsf(crealf(z)),fabsf(cimagf(z))));
      }
    }
  }
  if (out!=BS_E || !(peak>0 && isfinite(peak)) || !(total>0)) return -1;
  /* The two DMRS symbols are separated by two normal-CP symbols. Remove
   * the NR transmitter's carrier-dependent phase before estimating residual CFO. */
  const double dt=2.*BS_STEP/122880000., tau=2.*3.141592653589793;
  double turns=atan2(cimagf(rotation),crealf(rotation))/tau+remainder(carrier*dt,1.);
  *cfo=(int)lrint(remainder(turns,1.)/dt);
  for (int i=0;i<BS_E;i++) llr[i]=(int16_t)lrintf(soft[i]*(64.f/peak));
  return (float)(coherent/total);
}

static int bs_compare(const void *a,const void *b)
{
  const bs_candidate *x=a,*y=b;
  return (x->dmrs<y->dmrs)-(x->dmrs>y->dmrs);
}

/* first is the physical FFT bin of SSB subcarrier zero, supplied by the active NR raster. */
static int bs_search(const int16_t *iq,int n,int first,double carrier,bs_candidate c[BS_CAND])
{
  int valid=n-3*BS_STEP-BS_N+1;
  if (valid<=BS_CP || n>2*1228800 || first<0 || first>=BS_N) return 0;
  bs_workspace *w=calloc(1,sizeof(*w));
  float *powers=malloc((size_t)3*valid*sizeof(*powers));
  if (!w || !powers) { free(w); free(powers); return 0; }
  bs_init(w,first);bs_ranks(w,iq,n,valid,powers);
  int count=0;
  for (int id=0;id<3;id++) {
    float *p=powers+(size_t)id*valid;
    for (int peak=0;peak<BS_PEAKS;peak++) {
      int k=BS_CP;
      for (int i=BS_CP+1;i<valid;i++) if (p[i]>p[k]) k=i;
      if (!(p[k]>0)) break;
      for (int i=k-127;i<=k+127 && i<valid;i++) if (i>=0) p[i]=0;
      bs_z grid[4][240];bs_grid(w,iq,k,first,grid);
      bs_candidate *cand=&c[count];
      bs_identity(w,grid,id,cand);
      if (cand->pci<0 || cand->sss<0.025f) continue;
      cand->dmrs=0;
      for (int ibar=0;ibar<8;ibar++) {
        int16_t tmp[BS_E];
        int cfo=0;float q=bs_demod(grid,first,cand->pci,ibar,carrier,&cfo,tmp);
        if (q>cand->dmrs) {
          cand->dmrs=q; cand->ibar=ibar; cand->cfo=cfo; memcpy(cand->llr,tmp,sizeof(tmp));
        }
      }
      if (cand->dmrs<0.12f) continue;
      cand->pos=k;count++;
    }
  }
  free(powers);free(w);
  qsort(c,count,sizeof(*c),bs_compare);
  return count<4 ? count : 4;
}
#endif

static inline int bs_target_matches(int target, int pci)
{
  return pci >= 0 && pci < 1008 && (target < 0 || target == pci);
}
