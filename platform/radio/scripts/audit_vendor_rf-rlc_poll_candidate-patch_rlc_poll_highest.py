"""One-source, default-off RLC AM poll timeout candidate. No remote actions.

Apply ONLY to the owned gNB source/build; the source is also linked by UE builds,
so deployment must not rebuild or replace UE/reference binaries. The experiment
is process-wide for AM entities: the AM entity has no bearer/role identity.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path

BEFORE_SHA = '9283de37d39d7187f79cf07ba1118af0160778bb2067b7858df993e74b002a48'
MARKER = 'OAI_RLC_POLL_HIGHEST_SN'
INIT = r'''
/* Opt-in gNB experiment; no public layout/ABI change. The selected deployment
 * builds only nr-softmodem. This is process-wide for AM entities (including SRB).
 * Environment is read once, on the first AM clock update; never per PDU/ACK.
 */
static pthread_once_t rlc_poll_strategy_once = PTHREAD_ONCE_INIT;
static int rlc_poll_highest_sn;

static void rlc_poll_strategy_init(void)
{
  const char *value = getenv("OAI_RLC_POLL_HIGHEST_SN");
  rlc_poll_highest_sn = value != NULL && strcmp(value, "1") == 0;
  fprintf(stderr, "OAI_RLC_POLL_STRATEGY {\"schema\":1,\"enabled\":%s,"
                  "\"scope\":\"process_all_am\",\"selection\":\"%s\"}\n",
          rlc_poll_highest_sn ? "true" : "false",
          rlc_poll_highest_sn ? "highest_wait_sn" : "legacy_wait_head");
  fflush(stderr);
}

static int rlc_poll_highest_enabled(void)
{
  pthread_once(&rlc_poll_strategy_once, rlc_poll_strategy_init);
  return rlc_poll_highest_sn;
}

'''
OLD_SELECTION = '''  /* retransmit the SDU at the head of wait list, this is the case
   * "consider any RLC SDU which has not been positively acknowledged for
   * retransmission" of 36.322 5.3.3.4.
   * We don't search for the highest SN, it's simpler to just take the head
   * of wait list. This can be changed if needed.
   */
  cur = entity->wait_list;

  /* todo: do we need to for check cur == NULL?
   * It seems that no, the wait list should not be empty here, but not sure.
   */
'''
NEW_SELECTION = '''  /* 38.322 5.3.3.4 permits any unacknowledged SDU. Default preserves
   * the original head choice; opt-in chooses highest outstanding wait SN.
   * Compare modulo tx_next_ack, never the raw SN integer. Keep the FIRST
   * segment of that SN so the existing loop moves every waiting segment.
   * This may be below tx_next-1 if that last submitted SN was already ACKed.
   */
  nr_rlc_sdu_segment_t **wait_link = &entity->wait_list;
  nr_rlc_sdu_segment_t *wait_prev = NULL;
  cur = entity->wait_list;
  if (rlc_poll_highest_enabled()) {
    /* Empty wait is possible when a stalled window has only retx segments.
     * force_poll remains set for the next normally generated data PDU.
     * Do not dereference NULL or fabricate an outstanding SDU.
     */
    if (cur == NULL)
      return;
    nr_rlc_sdu_segment_t *prev = cur;
    for (nr_rlc_sdu_segment_t *p = cur->next; p != NULL; p = p->next) {
      if (sn_compare_tx(entity, p->sdu->sn, cur->sdu->sn) > 0) {
        cur = p;
        wait_link = &prev->next;
        wait_prev = prev;
      }
      prev = p;
    }
  }
'''

def transform(source):
    if MARKER in source:
        raise ValueError('already patched; refuse to overwrite source/backup')
    for anchor in ('#include <string.h>\n', OLD_SELECTION,
                   '    entity->wait_list = cur->next;\n    if (entity->wait_list == NULL)\n       entity->wait_end = NULL;\n',
                   '    cur = entity->wait_list;\n  } while (cur != NULL && cur->sdu->sn == retransmit_sn);'):
        if source.count(anchor) != 1:
            raise ValueError('source anchor is missing or ambiguous: ' + repr(anchor[:70]))
    source = source.replace('#include <string.h>\n', '#include <string.h>\n#include <pthread.h>\n', 1)
    source = source.replace('/* for a given SDU/SDU segment,', INIT + '/* for a given SDU/SDU segment,', 1)
    source = source.replace(OLD_SELECTION, NEW_SELECTION, 1)
    source = source.replace('    entity->wait_list = cur->next;\n    if (entity->wait_list == NULL)\n       entity->wait_end = NULL;\n',
                            '    *wait_link = cur->next;\n    if (entity->wait_end == cur)\n      entity->wait_end = wait_prev;\n', 1)
    source = source.replace('    cur = entity->wait_list;\n  } while (cur != NULL && cur->sdu->sn == retransmit_sn);',
                            '    cur = *wait_link;\n  } while (cur != NULL && cur->sdu->sn == retransmit_sn);', 1)
    clock_anchor = '  entity->t_current = now;\n\n  check_t_poll_retransmit(entity);'
    if source.count(clock_anchor) != 1:
        raise ValueError('AM clock initialization anchor changed')
    source = source.replace(clock_anchor,
        '  /* Initialize/report mode once when the first AM entity receives time.\n'
        '   * No timeout is required for mode evidence; pthread_once is thread-safe. */\n'
        '  (void)rlc_poll_highest_enabled();\n\n' + clock_anchor, 1)
    return source

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('source', type=Path)
    p.add_argument('--output', required=True, type=Path, help='New standalone candidate file; never overwrite input')
    args = p.parse_args()
    before = args.source.read_bytes()
    if hashlib.sha256(before).hexdigest() != BEFORE_SHA:
        raise SystemExit('source SHA changed; requires explicit new review')
    after = transform(before.decode()).encode()
    if args.output.resolve() == args.source.resolve() or args.output.exists():
        raise SystemExit('output must be a new file, distinct from input')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(after)
    args.output.with_suffix('.patch').write_text(''.join(difflib.unified_diff(before.decode().splitlines(True), after.decode().splitlines(True),
        fromfile='a/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c', tofile='b/openair2/LAYER2/nr_rlc/nr_rlc_entity_am.c')), encoding='utf-8')
    print(json.dumps({'before_sha256': hashlib.sha256(before).hexdigest(), 'after_sha256': hashlib.sha256(after).hexdigest(),
                      'default': 0, 'env': MARKER, 'ue_or_remote_changed': False}))

if __name__ == '__main__':
    main()
