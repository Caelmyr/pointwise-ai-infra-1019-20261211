from math import isfinite
import unittest

from vectorquay.calibrate.contracts import Scenario, road_scene
from vectorquay.codec.service import compile_edition, decoded_vectors, encoded_size, inspect, read_wire, wire_bytes
from vectorquay.samples.contracts import Vector


class TestCodec(unittest.TestCase):
    def setUp(self):
        self.fixture, _ = road_scene()
        self.vectors = self.fixture.ingestion(2)

    def compile(self, encoding, **options):
        return compile_edition(dict(options, vectors=self.vectors, encoding=encoding))

    def test_nondivisible_block_tail(self):
        edition = self.compile('i8', block_size=7)
        record = edition.records[0]
        self.assertEqual([b.start for b in record.blocks], [0, 7, 14])
        self.assertEqual([len(b.codes) for b in record.blocks], [7, 7, 2])
        restored = read_wire(wire_bytes(edition))
        self.assertEqual(restored, edition)
        self.assertEqual(len(next(decoded_vectors(restored)).values), 16)

    def test_zero_block_has_finite_scale_and_exact_zero(self):
        source = Scenario((Vector('idle', (0.0,) * 4, (True,) * 4),), 4).ingestion(1)
        edition = compile_edition({'vectors': source, 'encoding': 'i8x', 'block_size': 3})
        self.assertEqual([block.scale for block in edition.records[0].blocks], [1.0, 1.0])
        self.assertTrue(all(isfinite(block.scale) for block in edition.records[0].blocks))
        self.assertEqual(next(decoded_vectors(edition)).values, (0.0,) * 4)
        self.assertEqual(edition.records[0].overrides, ())

    def test_lossy_quantizer_and_coordinate_patches(self):
        lossy = self.compile('i8', max_error=0.01)
        exact = self.compile('i8x', max_error=0.01)
        self.assertEqual([row.values[1] for row in decoded_vectors(lossy)], [0.0, 0.0])
        self.assertEqual([row.values[1] for row in decoded_vectors(exact)], [2.0, 3.0])
        self.assertEqual([row.overrides for row in exact.records], [((1, 2.0),), ((1, 3.0),)])
        self.assertEqual(inspect(exact)['override_count'], 2)

    def test_allocated_bytes_match_physical_encoding(self):
        expected = {'f64': 295, 'i8': 87, 'i8x': 107}
        for kind, exact in expected.items():
            with self.subTest(kind=kind):
                edition = self.compile(kind, max_error=0.01)
                self.assertEqual(encoded_size(edition), exact)
                packed = wire_bytes(edition)
                self.assertEqual(len(packed), exact)
                self.assertEqual(read_wire(packed), edition)

    def test_masked_large_coordinate_cannot_affect_scale(self):
        clean, _ = road_scene(mask=True)
        batch = clean.ingestion(2, 3)
        for row in batch['batches'][0]:
            row['values'][row['offset']] = 10**15
        edition = compile_edition({'vectors': batch, 'encoding': 'i8'})
        self.assertEqual(next(decoded_vectors(edition)).values[:2], (0.0, 2.0))
        self.assertEqual(edition.records[0].blocks[0].scale, 2 / 127)
        self.assertEqual(edition.records[1].blocks[0].codes[0], 0)

    def test_truncated_and_trailing_binary_are_rejected(self):
        raw = wire_bytes(self.compile('i8x', max_error=0.01))
        for bad in (raw[:-1], raw + b'x', b'Q' + raw[1:], b''):
            with self.subTest(raw_size=len(bad)), self.assertRaises(ValueError):
                read_wire(bad)
        self.assertEqual(read_wire(raw).encoding, 'i8x')

    def test_subnormal_scale_never_rounds_to_zero(self):
        source = Scenario((Vector('tiny', (5e-324, 0.0), (True, True)),), 2).ingestion(1)
        edition = compile_edition({'vectors': source, 'encoding': 'i8'})
        self.assertGreater(edition.records[0].blocks[0].scale, 0)
        self.assertEqual(next(decoded_vectors(edition)).values, (5e-324, 0.0))
        self.assertEqual(read_wire(wire_bytes(edition)), edition)
