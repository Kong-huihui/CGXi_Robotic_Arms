/* Offline prototype only. Not installed or included by any production source.
 * Caller owns env parsing, per-task freshness flags and asynchronous reporting.
 * This helper never changes LLRs or reads beyond the completed rate buffer.
 */
#ifndef VENDOR_RF_LDPC_QUANT_PROTOTYPE_H
#define VENDOR_RF_LDPC_QUANT_PROTOTYPE_H
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

typedef struct {
  uint32_t sampled, unavailable_tail, zero, clip8, near_rail16, peak;
  uint64_t abs_sum;
  bool rate_unmatch_completed, dimensions_valid;
} vrf_ldpc_quant_stats;

/* d excludes punctured leading2*Z bits. Filler interval in d is
 * [K-F-2*Z,K-2*Z). N=(Kc-2)*Z; Ncb<=N is the actual rate buffer.
 * Ncb..N may be read by the decoder packing path, but is not established to
 * belong to the current HARQ accumulation. Mark it unavailable, never sample.
 * rm_done must be set only by THIS task after successful rate unmatching.
 * It does not mean every d word was received this round: valid HARQ history
 * and untransmitted zero positions are intentionally included.
 */
static inline vrf_ldpc_quant_stats
vrf_ldpc_quant_probe(const int16_t *d, uint32_t N, uint32_t Ncb,
                    uint32_t filler_start, uint32_t filler_count,
                    bool rm_done, unsigned budget)
{
  vrf_ldpc_quant_stats q = {0};
  q.rate_unmatch_completed = rm_done;
  if (!rm_done || !d || !N || Ncb > N || filler_start > N
      || filler_count > N - filler_start || !budget || budget > 128)
    return q;
  q.dimensions_valid = true;
  const uint32_t eligible = N - filler_count;
  const uint32_t count = eligible < budget ? eligible : budget;
  if (!count) return q;
  for (uint32_t probe = 0; probe < count; ++probe) {
    /* Midpoint probes cover the whole non-filler codeword without phase-locked
     * QAM-bit selection. This is a sample estimate, not an exact clip rate. */
    uint32_t index = (uint32_t)(((uint64_t)(2 * probe + 1) * eligible) / (2 * count));
    if (index >= filler_start) index += filler_count;
    if (index >= Ncb) { q.unavailable_tail++; continue; }
    const int32_t value = d[index];
    const uint32_t mag = value < 0 ? (uint32_t)-value : (uint32_t)value;
    q.sampled++;
    q.zero += value == 0;
    q.clip8 += value < -128 || value > 127;
    q.near_rail16 += mag >= 32760;
    if (mag > q.peak) q.peak = mag;
    q.abs_sum += mag;
  }
  return q;
}

/* Scalar model of the optional experiment, NOT used by the probe:
 * sar16(x,1) followed by packs_epi16. Production candidate should use two
 * SIMD srai_epi16(...,1) inside the existing packing loop, selected outside
 * the loop by one cached default-zero flag. Never shift d in-place.
 */
static inline int8_t vrf_ldpc_pack_shift_model(int16_t input, unsigned shift)
{
  int32_t x = input;
  if (shift == 1) x = x >= 0 ? x / 2 : -((-x + 1) / 2);
  if (x > 127) x = 127;
  if (x < -128) x = -128;
  return (int8_t)x;
}
#endif
