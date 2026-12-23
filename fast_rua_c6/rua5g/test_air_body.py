"""Offline, standard-library checks for the RUA lossless image envelope."""
import base64
import hashlib
import json
import struct
import unittest
from unittest.mock import patch
import zlib

import air_body as air


def jpeg(index):
    # A one-pixel grayscale JPEG with a different comment per frame. Vary
    # its length to exercise all three Base64 padding cases.
    comment = bytes(range(256)) + b'x' * index
    return (b'\xff\xd8\xff\xfe' + struct.pack('!H', len(comment) + 2) + comment
            + b'\xff\xdb\x00\x43\x00' + b'\x01' * 64
            + bytes.fromhex('ffc0 000b 08 0001 0001 01 01 11 00')
            + bytes.fromhex('ffc4 0014 00 01') + bytes(16)
            + bytes.fromhex('ffc4 0014 10 01') + bytes(16)
            + bytes.fromhex('ffda 0008 01 01 00 00 3f 00 3f ffd9'))


def body(indices, text='把蓝色的物体放到盒子里面。\n"保留" \\ 与 \x00'):
    content = [{'type': 'text', 'text': text}]
    for i in indices:
        url = air.TAG.decode('ascii') + base64.b64encode(jpeg(i)).decode('ascii')
        content.append({'type': 'image_url', 'image_url': {'url': url}})
    obj = {'messages': [{'role': 'user', 'content': content}], 'stream': False}
    # Whitespace and UTF-8 must survive without JSON reserialization.
    return b' \n' + json.dumps(obj, ensure_ascii=False, indent=2).encode('utf8') + b'\r\n'


def metadata_packet(meta, tail=b''):
    compressed = zlib.compress(meta)
    return hashlib.sha256(meta).digest() + air.UINT.pack(len(compressed)) + compressed + tail


class AirBodyTests(unittest.TestCase):
    def exchange(self, indices, previous=None, text=None):
        original = body(indices) if text is None else body(indices, text)
        prior = {} if previous is None else previous
        before = prior.copy()
        packet, keys, sent_hits = air.pack(original, set(prior))
        restored, frames, got_hits = air.unpack(packet, prior)
        expected = {hashlib.sha256(jpeg(i)).digest(): base64.b64encode(jpeg(i))
                    for i in indices}
        self.assertEqual(restored, original)
        self.assertEqual(frames, expected)
        self.assertEqual(keys, set(expected))
        self.assertEqual(sent_hits, got_hits)
        self.assertEqual(got_hits, sum(hashlib.sha256(jpeg(i)).digest() in prior
                                       for i in indices))
        images = json.loads(restored)['messages'][0]['content'][1:]
        self.assertEqual([base64.b64decode(item['image_url']['url'].split(',', 1)[1],
                                           validate=True) for item in images],
                         [jpeg(i) for i in indices])
        self.assertEqual(prior, before)
        return packet, frames

    def test_text_two_and_eight_images(self):
        for n in (0, 2, 8):
            with self.subTest(n=n):
                self.exchange(range(n))

    def test_reordered_repeated_partial_hits_and_eviction(self):
        first, cache = self.exchange([0, 1, 2])
        hit, cache = self.exchange([2, 1, 0], cache, '换个位置。')
        self.assertLess(len(hit), len(first))
        _, cache = self.exchange([2, 2, 3], cache)
        _, cache = self.exchange([0, 3], cache)
        _, cache = self.exchange([], cache)
        self.assertEqual(cache, {})
        self.exchange([0, 3], cache)

    def test_fresh_connection_and_missing_reference(self):
        original = body([0, 1])
        initial, cache = self.exchange([0, 1])
        referenced, _ = self.exchange([0, 1], cache)
        self.assertNotEqual(referenced, initial)
        with self.assertRaises(ValueError):
            air.unpack(referenced, {})
        partial = cache.copy()
        partial.popitem()
        with self.assertRaises(ValueError):
            air.unpack(referenced, partial)
        fresh, keys, hits = air.pack(original, set())
        self.assertEqual(hits, 0)
        self.assertEqual(keys, set(cache))
        self.assertEqual(air.unpack(fresh, {})[0], original)

    def test_wrong_cached_bytes_rejected(self):
        _, cache = self.exchange([0, 1])
        packet, _ = self.exchange([1, 0], cache)
        key = next(iter(cache))
        cache[key] = base64.b64encode(jpeg(7))
        with self.assertRaises(ValueError):
            air.unpack(packet, cache)

    def test_all_truncations_and_trailing_bytes(self):
        full, cache = self.exchange([0, 1])
        refs, _ = self.exchange([0, 1], cache)
        for packet in (full, refs):
            for i in range(len(packet)):
                with self.assertRaises((ValueError, zlib.error), msg=f'prefix {i}'):
                    air.unpack(packet[:i], cache)
            with self.assertRaises(ValueError):
                air.unpack(packet + b'x', cache)

    def test_bad_digest_image_and_declared_lengths(self):
        packet, _ = self.exchange([2, 3])
        field = 36 + air.UINT.unpack_from(packet, 32)[0]
        for i in (0, 31, field + 4, len(packet) - 1):
            bad = bytearray(packet)
            bad[i] ^= 1
            with self.subTest(offset=i), self.assertRaises(ValueError):
                air.unpack(bytes(bad), {})
        for offset in (32, field):
            bad = bytearray(packet)
            air.UINT.pack_into(bad, offset, 0xffffffff)
            with self.assertRaises(ValueError):
                air.unpack(bytes(bad), {})

    def test_illegal_image_slots_and_text(self):
        for original in (b'{"v":"hello\0world"}', body(range(9)),
                         b'"' + air.TAG + b'AAAA', b'"' + air.TAG + b'"',
                         b'"' + air.TAG + b'!!!!"', b'"' + air.TAG + b'Zh=="',
                         b'"' + air.TAG + b'Y Q=="'):
            with self.subTest(prefix=original[:40]), self.assertRaises(ValueError):
                air.pack(original, set())

    def test_invalid_compressed_stream(self):
        for data in (b'bad stream', zlib.compress(b'{}')[:-1],
                     zlib.compress(b'{}') + zlib.compress(b'{}')):
            packet = hashlib.sha256(b'{}').digest() + air.UINT.pack(len(data)) + data
            with self.assertRaises((ValueError, zlib.error)):
                air.unpack(packet, {})

    def test_illegal_slot_markers_and_excess_count(self):
        for meta in (b'not-a-tag\0end', (air.TAG + b'\0') * 9):
            packet = metadata_packet(meta, (air.UINT.pack(1) + b'X') * 9)
            with self.assertRaises(ValueError):
                air.unpack(packet, {})

    def test_bounded_packet_and_inflated_template(self):
        # Small caps exercise the production length checks without large fixtures.
        with patch.object(air, 'LIMIT', 512):
            exact = b'"' + b'A' * 510 + b'"'
            packet, _, _ = air.pack(exact, set())
            self.assertEqual(air.unpack(packet, {})[0], exact)
            with self.assertRaises(ValueError):
                air.pack(exact + b' ', set())
            with self.assertRaises(ValueError):
                air.unpack(bytes(513), {})
            inflated = metadata_packet(b'A' * 8192)
            self.assertLess(len(inflated), air.LIMIT)
            with self.assertRaises(ValueError):
                air.unpack(inflated, {})

    def test_reconstructed_size_limit_even_on_cache_hit(self):
        original = body([0, 1])
        _, cache = self.exchange([0, 1])
        for prior in ({}, cache):
            packet, _, _ = air.pack(original, set(prior))
            self.assertLess(len(packet), len(original))
            with patch.object(air, 'LIMIT', len(original)):
                self.assertEqual(air.unpack(packet, prior)[0], original)
            with patch.object(air, 'LIMIT', len(original) - 1), self.assertRaises(ValueError):
                air.unpack(packet, prior)


if __name__ == '__main__':
    unittest.main()
