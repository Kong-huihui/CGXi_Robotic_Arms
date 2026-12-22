#ifndef GNB_RX_CAPTURE_H
#define GNB_RX_CAPTURE_H
/* Diagnostic-only private adapter. No RF/control or waveform mutation. */
#include <stdatomic.h>
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <unistd.h>
#include <time.h>

#define GRC_RATE UINT64_C(122880000)
#define GRC_START (GRC_RATE * 25)
#define GRC_BLOCK 61440u
#define GRC_RECORDS 80u
#define GRC_SAMPLES ((size_t)GRC_BLOCK * GRC_RECORDS)
#define GRC_BYTES (GRC_SAMPLES * 4)

struct grc_record {
  uint64_t call, raw_timestamp, relative_timestamp, monotonic_ns;
  uint32_t nsamps, output_sample_offset;
};
static struct {
  bool enabled, initialized;
  int data_fd, meta_fd;
  /* 0 waiting, 1 capturing, 2 complete immutable, 3 failed immutable. */
  _Atomic int state;
  int16_t *data;
  struct grc_record records[GRC_RECORDS];
  uint64_t calls, origin, previous_relative_end, rx_frequency, tx_frequency;
  unsigned count;
  const char *error;
} grc;

static int grc_write_all(int fd, const void *data, size_t n)
{
  const unsigned char *p = data;
  while (n) {
    ssize_t v = write(fd, p, n);
    if (v < 0 && errno == EINTR) continue;
    if (v <= 0) return -1;
    p += v;
    n -= (size_t)v;
  }
  return 0;
}

static void grc_export(void)
{
  if (!grc.enabled) return;
  /* An incomplete producer may still exist during exit: do not inspect its
   * mutable fields or buffer. Terminal release/acquire publishes immutable data. */
  const int state = atomic_load_explicit(&grc.state, memory_order_acquire);
  bool complete = state == 2;
  const char *status = complete ? "complete" : state == 3 ? "capture_error" : "incomplete";
  if (complete && grc_write_all(grc.data_fd, grc.data, GRC_BYTES)) {
    status = "data_write_error";
    complete = false;
  }
  if (close(grc.data_fd) && complete) { status = "data_close_error"; complete = false; }
  FILE *out = fdopen(grc.meta_fd, "w");
  if (!out) { close(grc.meta_fd); return; }
  fprintf(out, "{\"schema\":1,\"status\":\"%s\",\"format\":\"int16_le_iq_ch0\","
          "\"sample_rate\":%llu,\"rx_frequency\":%llu,\"tx_frequency\":%llu,"
          "\"requested_start_relative\":%llu,\"requested_samples\":%zu,"
          "\"data_bytes\":%zu,\"records_expected\":%u,\"raw_freshness_proven\":false,"
          "\"export_phase\":\"atexit\",\"records\":[",
          status, (unsigned long long)GRC_RATE, (unsigned long long)grc.rx_frequency,
          (unsigned long long)grc.tx_frequency, (unsigned long long)GRC_START,
          GRC_SAMPLES, complete ? GRC_BYTES : (size_t)0, GRC_RECORDS);
  if (state == 2 || state == 3) {
    for (unsigned i = 0; i < grc.count; ++i) {
      const struct grc_record *r = &grc.records[i];
      fprintf(out, "%s{\"call\":%llu,\"raw_timestamp\":%llu,\"relative_timestamp\":%llu,"
              "\"nsamps\":%u,\"output_sample_offset\":%u,\"monotonic_ns\":%llu}",
              i ? "," : "", (unsigned long long)r->call, (unsigned long long)r->raw_timestamp,
              (unsigned long long)r->relative_timestamp, r->nsamps, r->output_sample_offset,
              (unsigned long long)r->monotonic_ns);
    }
    fprintf(out, "],\"origin\":%llu,\"error\":\"%s\"}\n",
            (unsigned long long)grc.origin, grc.error ? grc.error : "");
  } else {
    fputs("]}\n", out);
  }
  if (ferror(out)) { /* Missing/truncated metadata is rejected by offline validation. */ }
  fclose(out);
}

static int grc_initialize(double sample_rate, int rx_channels, int tx_channels,
                          double rx_frequency, double tx_frequency)
{
  const char *mode = getenv("DPDKRF_GNB_RX_CAPTURE");
  const char *dir = getenv("DPDKRF_GNB_RX_CAPTURE_DIR");
  if (!mode) return dir ? -1 : 0;
  if (strcmp(mode, "1") || !dir || grc.initialized || getenv("DPDKRF_IQ_DIAGNOSTICS")) return -1;
  if (sample_rate != (double)GRC_RATE || rx_channels != 1 || tx_channels != 1 ||
      rx_frequency < 1 || rx_frequency > 100000000000.0 || tx_frequency != rx_frequency) return -1;
  const uint16_t endian_check = 1;
  if (*(const unsigned char *)&endian_check != 1) return -1;
  char resolved[PATH_MAX];
  const char prefix[] = "/home/yuzhuo/fix_oran/hardware_migration_20261113/private/";
  if (!realpath(dir, resolved) || strncmp(resolved, prefix, sizeof(prefix)-1) ||
      strlen(resolved) <= sizeof(prefix)-1) return -1;
  int dirfd = open(resolved, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
  if (dirfd < 0) return -1;
  grc.data_fd = openat(dirfd, "gnb-rx-40ms.iq16", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
  if (grc.data_fd < 0) { close(dirfd); return -1; }
  grc.meta_fd = openat(dirfd, "gnb-rx-40ms.json", O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW | O_CLOEXEC, 0600);
  close(dirfd);
  if (grc.meta_fd < 0) { close(grc.data_fd); return -1; }
  if (posix_memalign((void **)&grc.data, 64, GRC_BYTES)) {
    close(grc.data_fd); close(grc.meta_fd); return -1;
  }
  memset(grc.data, 0, GRC_BYTES); /* Touch all pages before RF threads begin. */
  grc.rx_frequency = (uint64_t)rx_frequency;
  grc.tx_frequency = (uint64_t)tx_frequency;
  if (atexit(grc_export)) { close(grc.data_fd); close(grc.meta_fd); free(grc.data); grc.data = NULL; return -1; }
  grc.initialized = grc.enabled = true;
  fprintf(stderr, "DPDKRF_GNB_RX_CAPTURE ready start_relative=%llu samples=%zu export=atexit\n",
          (unsigned long long)GRC_START, GRC_SAMPLES);
  return 0;
}

static void grc_fail(const char *reason)
{
  grc.error = reason;
  atomic_store_explicit(&grc.state, 3, memory_order_release);
}

/* Called by the single existing RX adapter thread, after successful read and
 * epoch conversion. No allocation, locks, logs, reductions, or file I/O. */
static void grc_record_read(const int16_t *samples, int nsamps, int channels,
                            uint64_t raw, uint64_t relative)
{
  if (!grc.enabled) return;
  const int state = atomic_load_explicit(&grc.state, memory_order_relaxed);
  if (state >= 2) return;
  ++grc.calls;
  if (channels != 1 || nsamps != (int)GRC_BLOCK || !samples || raw < relative) {
    grc_fail("read_dimensions_or_epoch"); return;
  }
  if (grc.calls == 1) {
    if (relative != 0) { grc_fail("first_relative_not_zero"); return; }
    grc.origin = raw;
  } else if (relative != grc.previous_relative_end || raw - relative != grc.origin) {
    grc_fail("read_timestamp_discontinuity"); return;
  }
  if (relative > UINT64_MAX-GRC_BLOCK) { grc_fail("timestamp_overflow"); return; }
  grc.previous_relative_end = relative + GRC_BLOCK;
  if (relative < GRC_START) return;
  if (relative != GRC_START + (uint64_t)grc.count * GRC_BLOCK || grc.count >= GRC_RECORDS) {
    grc_fail("capture_window_mismatch"); return;
  }
  atomic_store_explicit(&grc.state, 1, memory_order_relaxed);
  struct timespec now;
  if (clock_gettime(CLOCK_MONOTONIC_RAW, &now)) { grc_fail("clock_read_failed"); return; }
  struct grc_record *r = &grc.records[grc.count];
  *r = (struct grc_record){.call=grc.calls, .raw_timestamp=raw, .relative_timestamp=relative,
                          .monotonic_ns=(uint64_t)now.tv_sec * UINT64_C(1000000000) + now.tv_nsec,
                          .nsamps=GRC_BLOCK, .output_sample_offset=grc.count * GRC_BLOCK};
  memcpy(grc.data + (size_t)grc.count * GRC_BLOCK * 2, samples, GRC_BLOCK * 4);
  if (++grc.count == GRC_RECORDS) atomic_store_explicit(&grc.state, 2, memory_order_release);
}
#endif
