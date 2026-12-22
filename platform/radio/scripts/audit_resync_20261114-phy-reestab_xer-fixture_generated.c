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

static int legacy_complete(uint8_t *buffer, size_t buffer_size, int64_t rrc_TransactionIdentifier)
{
  asn_enc_rval_t enc_rval;
  NR_UL_DCCH_Message_t ul_dcch_msg;
  NR_RRCReestablishmentComplete_t *rrcReestablishmentComplete;

  memset((void *)&ul_dcch_msg,0,sizeof(NR_UL_DCCH_Message_t));
  ul_dcch_msg.message.present            = NR_UL_DCCH_MessageType_PR_c1;
  ul_dcch_msg.message.choice.c1          = CALLOC(1, sizeof(struct NR_UL_DCCH_MessageType__c1));
  ul_dcch_msg.message.choice.c1->present = NR_UL_DCCH_MessageType__c1_PR_rrcReestablishmentComplete;
  ul_dcch_msg.message.choice.c1->choice.rrcReestablishmentComplete = CALLOC(1, sizeof(NR_RRCReestablishmentComplete_t));

  rrcReestablishmentComplete = ul_dcch_msg.message.choice.c1->choice.rrcReestablishmentComplete;
  rrcReestablishmentComplete->rrc_TransactionIdentifier = rrc_TransactionIdentifier;
  rrcReestablishmentComplete->criticalExtensions.present = NR_RRCReestablishmentComplete__criticalExtensions_PR_rrcReestablishmentComplete;
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete = CALLOC(1, sizeof(NR_RRCReestablishmentComplete_IEs_t));
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete->lateNonCriticalExtension = NULL;
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete->nonCriticalExtension = NULL;

  if ( LOG_DEBUGFLAG(DEBUG_ASN1) ) {
    xer_fprint(stdout, &asn_DEF_NR_UL_CCCH_Message, (void *)&ul_dcch_msg);
  }

  enc_rval = uper_encode_to_buffer(&asn_DEF_NR_UL_DCCH_Message,
                                   NULL,
                                   (void *)&ul_dcch_msg,
                                   buffer,
                                   buffer_size);
  AssertFatal (enc_rval.encoded > 0, "ASN1 message encoding failed (%s, %lu)!\n", enc_rval.failed_type->name, enc_rval.encoded);
  LOG_D(NR_RRC,"[UE] RRCReestablishmentComplete Encoded %zd bits (%zd bytes)\n", enc_rval.encoded, (enc_rval.encoded+7)/8);
  ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_NR_UL_DCCH_Message, &ul_dcch_msg);
  return((enc_rval.encoded+7)/8);
}

static int fixed_complete(uint8_t *buffer, size_t buffer_size, int64_t rrc_TransactionIdentifier)
{
  asn_enc_rval_t enc_rval;
  NR_UL_DCCH_Message_t ul_dcch_msg;
  NR_RRCReestablishmentComplete_t *rrcReestablishmentComplete;

  memset((void *)&ul_dcch_msg,0,sizeof(NR_UL_DCCH_Message_t));
  ul_dcch_msg.message.present            = NR_UL_DCCH_MessageType_PR_c1;
  ul_dcch_msg.message.choice.c1          = CALLOC(1, sizeof(struct NR_UL_DCCH_MessageType__c1));
  ul_dcch_msg.message.choice.c1->present = NR_UL_DCCH_MessageType__c1_PR_rrcReestablishmentComplete;
  ul_dcch_msg.message.choice.c1->choice.rrcReestablishmentComplete = CALLOC(1, sizeof(NR_RRCReestablishmentComplete_t));

  rrcReestablishmentComplete = ul_dcch_msg.message.choice.c1->choice.rrcReestablishmentComplete;
  rrcReestablishmentComplete->rrc_TransactionIdentifier = rrc_TransactionIdentifier;
  rrcReestablishmentComplete->criticalExtensions.present = NR_RRCReestablishmentComplete__criticalExtensions_PR_rrcReestablishmentComplete;
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete = CALLOC(1, sizeof(NR_RRCReestablishmentComplete_IEs_t));
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete->lateNonCriticalExtension = NULL;
  rrcReestablishmentComplete->criticalExtensions.choice.rrcReestablishmentComplete->nonCriticalExtension = NULL;

  if ( LOG_DEBUGFLAG(DEBUG_ASN1) ) {
    xer_fprint(stdout, &asn_DEF_NR_UL_DCCH_Message, (void *)&ul_dcch_msg);
  }

  enc_rval = uper_encode_to_buffer(&asn_DEF_NR_UL_DCCH_Message,
                                   NULL,
                                   (void *)&ul_dcch_msg,
                                   buffer,
                                   buffer_size);
  AssertFatal (enc_rval.encoded > 0, "ASN1 message encoding failed (%s, %lu)!\n", enc_rval.failed_type->name, enc_rval.encoded);
  LOG_D(NR_RRC,"[UE] RRCReestablishmentComplete Encoded %zd bits (%zd bytes)\n", enc_rval.encoded, (enc_rval.encoded+7)/8);
  ASN_STRUCT_FREE_CONTENTS_ONLY(asn_DEF_NR_UL_DCCH_Message, &ul_dcch_msg);
  return((enc_rval.encoded+7)/8);
}

int main(int argc, char **argv)
{
  if (argc != 4) return 64;
  int fixed = atoi(argv[1]);
  fixture_debug = atoi(argv[2]);
  int tid = atoi(argv[3]);
  if ((fixed != 0 && fixed != 1) || (fixture_debug != 0 && fixture_debug != 1) || tid < 0 || tid > 3) return 65;
  uint8_t buffer[256] = {0};
  int size = fixed ? fixed_complete(buffer, sizeof buffer, tid) : legacy_complete(buffer, sizeof buffer, tid);
  if (size <= 0 || size > (int)sizeof buffer) return 66;
  NR_UL_DCCH_Message_t *decoded = NULL;
  asn_dec_rval_t rval = uper_decode_complete(NULL, &asn_DEF_NR_UL_DCCH_Message,
                                             (void **)&decoded, buffer, (size_t)size);
  if (rval.code != RC_OK || !decoded || decoded->message.present != NR_UL_DCCH_MessageType_PR_c1
      || !decoded->message.choice.c1
      || decoded->message.choice.c1->present != NR_UL_DCCH_MessageType__c1_PR_rrcReestablishmentComplete)
    return 67;
  NR_RRCReestablishmentComplete_t *complete = decoded->message.choice.c1->choice.rrcReestablishmentComplete;
  if (!complete || complete->rrc_TransactionIdentifier != tid
      || complete->criticalExtensions.present != NR_RRCReestablishmentComplete__criticalExtensions_PR_rrcReestablishmentComplete
      || !complete->criticalExtensions.choice.rrcReestablishmentComplete) return 68;
  NR_RRCReestablishmentComplete_IEs_t *ies = complete->criticalExtensions.choice.rrcReestablishmentComplete;
  if (ies->lateNonCriticalExtension || ies->nonCriticalExtension) return 69;
  printf("\nFIXTURE_RESULT {\"fixed\":%d,\"debug\":%d,\"transaction_id\":%d,\"size\":%d,\"decoded_ok\":true,\"per_hex\":\"",
         fixed, fixture_debug, tid, size);
  for (int i = 0; i < size; ++i) printf("%02x", buffer[i]);
  puts("\"}");
  ASN_STRUCT_FREE(asn_DEF_NR_UL_DCCH_Message, decoded);
  return 0;
}
