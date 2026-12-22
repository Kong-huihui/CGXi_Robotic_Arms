/* Real ASN.1 types/codec only. This fixture does not start OAI, RF, NAS or security. */
#include <stdio.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <asn_application.h>
#include <per_encoder.h>
#include <per_decoder.h>
#include <xer_encoder.h>
#include "NR_UL-CCCH-Message.h"
#include "NR_UL-DCCH-Message.h"
#include "NR_RRCReestablishmentComplete.h"
#include "NR_RRCReestablishmentComplete-IEs.h"
static int fixture_debug;
#define CALLOC(n,s) calloc((n),(s))
#define LOG_DEBUGFLAG(x) (fixture_debug)
#define DEBUG_ASN1 0
#define NR_RRC 0
#define LOG_D(...) ((void)0)
#define AssertFatal(cond, ...) do { if (!(cond)) { fprintf(stderr, "fixture_assert:%s:%d\n", __FILE__, __LINE__); abort(); } } while (0)
