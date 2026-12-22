#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>

typedef struct {
  int16_t r;
  int16_t i;
} c16_t;

enum { FFT_SIZE = 4096, FIRST_CARRIER = 2458, BWP_RBS = 273, SC_PER_RB = 12 };

static c16_t symbols[FFT_SIZE * 2];
static bool require_same_symbol = true;
static bool test_uint32_limit;
static unsigned energy_calls;

/* Reference mean-square accumulator. The production helper keeps the OAI SIMD
 * primitive. This stub checks its input range and combines exact means. */
static uint32_t signal_energy_nodc(const c16_t *input, uint32_t length)
{
  const ptrdiff_t offset = input - symbols;
  assert(length > 0);
  assert(offset >= 0 && offset + length <= FFT_SIZE * 2);
  if (require_same_symbol)
    assert(offset + length <= FFT_SIZE);
  ++energy_calls;
  if (test_uint32_limit)
    return UINT32_MAX;

  uint64_t energy = 0;
  for (uint32_t i = 0; i < length; ++i) {
    const int64_t real = input[i].r;
    const int64_t imag = input[i].i;
    energy += real * real + imag * imag;
  }
  return energy / length;
}

#include "candidate_energy.inc"

static void test_cross_symbol_counterexample(void)
{
  for (int i = FIRST_CARRIER; i < FFT_SIZE; ++i)
    symbols[i].r = 2;
  for (int i = 0; i < 282; ++i)
    symbols[i].r = 32;

  const int allocation_sc = 160 * SC_PER_RB;
  const uint32_t corrected = pusch_symbol_energy(symbols, FFT_SIZE, FIRST_CARRIER, allocation_sc);
  require_same_symbol = false;
  const uint32_t legacy = signal_energy_nodc(symbols + FIRST_CARRIER, allocation_sc);
  require_same_symbol = true;
  assert(corrected == (uint32_t)((4 * 1638 + 1024 * 282) / allocation_sc));
  assert(legacy == (uint32_t)(4 * 1638 / allocation_sc));
  assert(corrected > 100 && legacy < 5);
  printf("Synthetic cross-bin allocation energy legacy=%u candidate=%u\n", legacy, corrected);
}

static void test_valid_bwp_allocations(void)
{
  uint64_t prefix[FFT_SIZE + 1] = {0};
  for (int bin = 0; bin < FFT_SIZE; ++bin) {
    const int r = (bin * 13) % 511 - 255;
    const int i = (bin * 71) % 481 - 240;
    symbols[bin] = (c16_t){r, i};
    prefix[bin + 1] = prefix[bin] + r * r + i * i;
  }

  unsigned count_all = 0;
  unsigned count_wrap = 0;
  for (int start_rb = 0; start_rb < BWP_RBS; ++start_rb) {
    const int first = (FIRST_CARRIER + SC_PER_RB * start_rb) % FFT_SIZE;
    for (int rb_size = 1; rb_size <= BWP_RBS - start_rb; ++rb_size) {
      const int width = SC_PER_RB * rb_size;
      const int end = first + width;
      const bool wraps = end > FFT_SIZE;
      uint64_t energy = wraps ? prefix[FFT_SIZE] - prefix[first] + prefix[end - FFT_SIZE]
                              : prefix[end] - prefix[first];
      const uint32_t expected = energy / width;
      energy_calls = 0;
      const uint32_t result = pusch_symbol_energy(symbols, FFT_SIZE, first, width);
      assert(energy_calls == (wraps ? 2u : 1u));
      /* A weighted average of two integer segment means loses at most one
       * integer unit compared with the mean of the concatenated samples. */
      assert(result <= expected && expected - result <= (wraps ? 1u : 0u));
      count_all++;
      count_wrap += wraps;
    }
  }
  assert(count_all == 37401 && count_wrap == 18769);
  printf("Checked %u legal 273-PRB allocation geometries (%u wrapping)\n", count_all, count_wrap);
}

static void test_boundaries(void)
{
  test_uint32_limit = true;
  const int first_bins[] = {0, FFT_SIZE - 12, FFT_SIZE - 1, FIRST_CARRIER};
  const int widths[] = {SC_PER_RB, SC_PER_RB, SC_PER_RB, SC_PER_RB * BWP_RBS};
  const unsigned expected_calls[] = {1, 1, 2, 2};
  for (unsigned i = 0; i < sizeof(first_bins) / sizeof(first_bins[0]); ++i) {
    energy_calls = 0;
    assert(pusch_symbol_energy(symbols, FFT_SIZE, first_bins[i], widths[i]) == UINT32_MAX);
    assert(energy_calls == expected_calls[i]);
  }
  test_uint32_limit = false;
}

int main(void)
{
  test_cross_symbol_counterexample();
  test_valid_bwp_allocations();
  test_boundaries();
  puts("PASS: PUSCH energy indexing, wrap, no-wrap invariance, and uint64 arithmetic");
  return 0;
}
