#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef struct { int16_t r, i; } c16_t;
#include "oai_sync_private_iq.h"

static int16_t reference(int64_t v)
{
  return v < -32768 ? -32768 : (v > 32767 ? 32767 : (int16_t)v);
}
int main(void)
{
  uint64_t checks = 0;
  for (int32_t v = -32768; v <= 32767; v++) {
    c16_t data[3] = {{1234, -5678}, {(int16_t)v, (int16_t)v}, {-2345, 6789}};
    oai_sync_private_iq_stats s = oai_sync_private_iq_x2(data + 1, 1);
    assert(data[0].r == 1234 && data[0].i == -5678 && data[2].r == -2345 && data[2].i == 6789);
    assert(data[1].r == reference((int64_t)v * 2) && data[1].i == data[1].r);
    assert(s.complex_samples == 1 && s.component_samples == 2);
    assert(s.clipped_components == (size_t)((v < -16384 || v > 16383) ? 2 : 0));
    c16_t staged = {reference((int64_t)v * 2), reference((int64_t)v * 2)};
    oai_sync_private_iq_x2(&staged, 1);
    assert(staged.r == reference((int64_t)v * 4));
    checks++;
  }
  uint32_t random = 185;
  for (size_t n = 0; n < 513; n++) {
    c16_t source[516], copy[516], expected[516];
    for (size_t j = 0; j < 516; j++) {
      random = random * 1664525U + 1013904223U;
      source[j].r = (int16_t)(random >> 16);
      random = random * 1664525U + 1013904223U;
      source[j].i = (int16_t)(random >> 16);
    }
    memcpy(copy, source, sizeof(copy));
    memcpy(expected, source, sizeof(expected));
    size_t clips = 0;
    for (size_t j = 1; j <= n; j++) {
      clips += source[j].r < -16384 || source[j].r > 16383;
      clips += source[j].i < -16384 || source[j].i > 16383;
      expected[j].r = reference((int64_t)source[j].r * 2);
      expected[j].i = reference((int64_t)source[j].i * 2);
    }
    oai_sync_private_iq_stats s = oai_sync_private_iq_x2(copy + 1, n);
    assert(memcmp(copy, expected, sizeof(copy)) == 0);
    assert(s.component_samples == 2 * n && s.complex_samples == n && s.clipped_components == clips);
    /* Repeat from the original source models independent reacquisition. */
    memcpy(copy, source, sizeof(copy));
    oai_sync_private_iq_x2(copy + 1, n);
    assert(memcmp(copy, expected, sizeof(copy)) == 0);
    checks++;
  }
  printf("{\"status\":\"passed\",\"checks\":%llu,\"all_int16_components\":65536,\"vector_boundaries\":513}\n",
         (unsigned long long)checks);
  return 0;
}
