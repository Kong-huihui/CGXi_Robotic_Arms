"""Local-only arithmetic over preserved telemetry; no network or RF action."""
from pathlib import Path
import hashlib
import json

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).with_name('nic-pcie-budget-20261116.json')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def analyze(case):
    source = ROOT / 'evidence' / (case + '-tcp') / 'result.json'
    data = json.loads(source.read_text(encoding='utf-8'))
    before, after = data['transport_before'], data['transport_after']
    roles = {}
    for role, capacity in [('gnb', 16e9 * 4 * 128 / 130), ('ue', 5e9 * 4 * 8 / 10)]:
        a, b = before['radio_threads'][role], after['radio_threads'][role]
        assert (a['pid'], a['process_start_ticks'], a['boot_id']) == (b['pid'], b['process_start_ticks'], b['boot_id'])
        elapsed = (b['sample_mono_ns'] - a['sample_mono_ns']) / 1e9
        ports = {}
        for port, pb in before[role]['ports'].items():
            pa = after[role]['ports'][port]
            sb, sa = pb['stats']['/ethdev/stats'], pa['stats']['/ethdev/stats']
            delta = {k: sa[k] - sb[k] for k in ('ipackets', 'opackets', 'ibytes', 'obytes', 'imissed', 'ierrors', 'oerrors', 'rx_nombuf')}
            assert min(delta.values()) >= 0
            rates = {}
            for direction, bytefield, packetfield in [('RX', 'ibytes', 'ipackets'), ('TX', 'obytes', 'opackets')]:
                nbytes, npackets = delta[bytefield], delta[packetfield]
                bit_rate = nbytes * 8 / elapsed
                rates[direction] = {
                    'observed_byte_delta': nbytes,
                    'observed_packet_delta': npackets,
                    'mean_counted_bytes_per_packet': nbytes / npackets if npackets else None,
                    'approx_Gbps_using_neighbor_thread_snapshot_interval': bit_rate / 1e9,
                    'Gbps_using_nominal_TCP_duration_not_exact_counter_interval': nbytes * 8 / data['requested_seconds'] / 1e9,
                    'approx_fraction_of_encoding_only_PCIe_capacity': bit_rate / capacity,
                    'approx_packets_per_second': npackets / elapsed,
                }
            xb, xa = pb.get('xstats', {}).get('/ethdev/xstats', {}), pa.get('xstats', {}).get('/ethdev/xstats', {})
            xfields = ('rx_total_bytes', 'rx_total_packets', 'rx_phy_bytes', 'tx_phy_bytes', 'rx_phy_packets', 'tx_phy_packets', 'rx_out_of_buffer', 'rx_phy_discard_packets')
            xd = {k: xa[k] - xb[k] for k in xfields if k in xa and k in xb}
            ports[port] = {
                'link_status': pb['link_status']['/ethdev/link_status'],
                'stats_delta': delta,
                'xstats_delta_separate_sequential_queries': xd,
                'rates': rates,
                'good_packets_before': sb['ipackets'],
                'good_packets_after': sa['ipackets'],
                'good_bytes_before': sb['ibytes'],
                'good_bytes_after': sa['ibytes'],
            }
        roles[role] = {
            'encoding_only_PCIe_capacity_Gbps_per_direction': capacity / 1e9,
            'neighboring_thread_snapshot_interval_s': elapsed,
            'ports': ports,
        }
    return {'case': case, 'source': str(source.relative_to(ROOT)), 'source_sha256': sha(source), 'roles': roles}


if __name__ == '__main__':
    report = {
        'scope': 'Local calculation only; successful-port counters give payload-volume evidence, not PCIe link utilization counters',
        'cases': [analyze('amp197'), analyze('long170')],
        'link_evidence': {'path': 'evidence/pcie-link-check.json', 'sha256': sha(ROOT / 'evidence/pcie-link-check.json')},
        'geometry': {
            'gnb': {'IQ_complex_samples_per_packet_per_bank': 2048, 'bytes_per_complex_sample': 4, 'header_bytes': 64,
                    'counted_packet_bytes': 8256, 'banks_transmitted': 8, 'sample_rate_per_bank': 122880000,
                    'ideal_all_bank_packets_per_second': 480000, 'ideal_payload_Gbps_each_direction': 31.70304,
                    'ideal_bank0_only_payload_Gbps': 3.96288,
                    'important': 'SISO host RX-skip/TX-zero skips host copies or writes zeros; it does not remove the other seven wire packet streams.'},
            'ue': {'counted_packet_bytes': 7730, 'active_IQ_samples_per_packet': 960,
                   'ideal_packets_per_second_per_port': 128000, 'ideal_counted_Gbps_per_port': 7.91552,
                   'unused_port': 'Port1 accepts initial4095 packets then has zero good-packet/byte increments while its imissed rises at the active-port packet rate. Its line-side offered traffic must not be counted as proven steady PCIe payload DMA.'},
        },
        'limits': [
            'DPDK counters have no individual query timestamps here. Adjacent per-role monotonic thread snapshots give approximate elapsed time; nominal TCP60s is not the exact telemetry interval.',
            'PCIe Gen4x4=63.015Gbps and Gen2x4=16Gbps per direction are encoding-only ceilings. TLP headers, DLLP/ACK, read requests/completions, descriptors/CQEs, alignment and transaction-size inefficiency consume additional capacity.',
            'RX and TX are opposite PCIe directions. Adding them and comparing the sum against one single-direction ceiling incorrectly declares saturation.',
            'Undrained unused-port ingress still uses NIC receive circuitry/buffers. Zero accepted bytes does not prove zero PCIe control transactions or zero shared-NIC contention.',
            'gNB is behind PCH bridge00:1d.0; UE behind00:1c.4. Actual DMI traffic, PCIe replay/credit stalls, root-complex/IMC traffic and current training contention were not measured.',
            'Existing AER snapshot has zero detailed counters; it cannot prove zero counter increments during the measured RF window.',
            'Near100% poll runtime with little runqueue delay does not exclude IRQ/SMI, cache misses, memory service delays or DMA burstiness inside that runtime.',
        ],
        'inference': 'Steady accepted payload is about half the encoding-only PCIe single-direction ceiling on each host. This rules out a simple nominal-linewidth arithmetic proof of saturation; it does not rule out short stalls or shared-resource contention.',
        'next_discriminator': 'Keep hardware and payload geometry unchanged; first compare runtime RX-burst limit32/16 versus64 with packetlead64 and all other settings fixed. No descriptor enlargement or PCIe-register change is proposed.',
    }
    OUT.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(json.dumps({'output': str(OUT), 'cases': len(report['cases'])}))
