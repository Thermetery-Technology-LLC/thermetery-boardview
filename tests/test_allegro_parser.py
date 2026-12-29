# SPDX-License-Identifier: LGPL-3.0-or-later
# Copyright (C) 2026 Thermetery Technology LLC

"""Synthetic binary BRD regression cases. No customer board data."""

from io import BytesIO
import json
from pathlib import Path
import struct
import unittest
from unittest.mock import patch

import board_export
from src.parsers import allegro_parser, boardview


def _board():
    """Small four-layer board, with deliberately non-sequential object IDs."""
    data = bytearray(0x1200)
    data[:4] = b"\x03\x15\x13\x00"
    data[0xf8:0x100] = b"allv16-6"
    struct.pack_into("<II", data, 0x44, 900, 17)
    struct.pack_into("<H", data, 0x16e, 4)
    struct.pack_into("<I", data, 0x26c, 10000)
    struct.pack_into("<I", data, 0x450, 4)
    labels = ["Socket", "EDGE", "P5", "A", "B", "SIG", "GND", "", "C", "R9"]
    for i, name in enumerate(labels, 1):
        data.extend(struct.pack("<I", i) + name.encode() + b"\0")
        data.extend(bytes(-len(data) % 4))
    struct.pack_into("<II", data, 0x194, len(labels), len(data) - 0x1200)
    positions = {}

    def record(tag, key, size, fields):
        positions[key] = len(data)
        buf = bytearray(size)
        struct.pack_into("<II", buf, 0, tag, key)
        for offset, value in fields.items():
            struct.pack_into("<I", buf, offset, value & 0xffffffff)
        data.extend(buf)

    record(0x06, 17, 36, {8: 900, 12: 1, 16: 2, 20: 83})
    record(0x07, 83, 40, {8: 54, 12: 62, 20: 3})
    record(0x07, 54, 40, {8: 17, 20: 10})  # unplaced
    record(0x2d, 62, 64, {12: 83, 28: 2540, 32: -508, 40: 71})
    # The two sides have coincident contacts, on different nets.
    for key, face, span in [(33, 0, 1), (34, 3, 1), (35, 0, 4)]:
        record(0x1c | face << 24, key, 392 + 84 * span,
               {48: 1 | span << 16, 92: 254, 96: 508, 100: 127})
    for key, label, stack in [(25, 4, 33), (26, 5, 34), (27, 9, 33)]:
        record(0x0d, key, 40, {8: label, 16: 254 if key != 27 else 0, 24: stack})
    for key, nxt, definition, link in [(71, 72, 25, 41), (72, 73, 26, 42),
                                        (73, 62, 27, 43)]:
        record(0x000c0232, key, 76, {12: link, 20: nxt, 24: 62, 32: definition})
    for key, name in [(41, 6), (42, 7), (43, 8)]:
        record(0x04, key, 20, {8: 42, 12: key + 100})
        record(0x1b, key + 100, 56, {12: name})

    # TOP -> through via -> second inner layer. Retain a sub-mil line.
    record(0x00060005, 81, 60, {12: 41, 48: 82})
    record(0x215, 82, 40, {8: 81, 12: 81, 20: 127, 24: 2794, 28: -508,
                            32: 3048, 36: -508})
    record(0x10120233, 55, 72, {12: 41, 24: 3048, 28: -508, 36: 35})
    record(0x02060005, 86, 60, {12: 41, 48: 87})
    record(0x16, 87, 40, {8: 86, 12: 86, 20: 127, 24: 3048, 28: -508,
                          32: 3098, 36: -458})
    record(0xfd010028, 90, 68, {12: 62, 32: 91})
    record(0x17, 91, 40, {8: 90, 12: 90, 28: -2540, 36: 2540})
    data.extend(struct.pack("<I", 0x27))
    struct.pack_into("<I", data, 0x14, len(labels) + len(positions))
    struct.pack_into("<I", data, 0x20, len(data))
    return data, positions


def _open(data, name="fixture.brd"):
    with patch.object(Path, "open", side_effect=lambda *a, **kw: BytesIO(data)):
        return boardview.parse(name)


class AllegroTests(unittest.TestCase):
    def test_binary_dispatch_and_sniff(self):
        raw, _ = _board()
        for name in ("board.BRD", "board.unknown"):
            with self.subTest(name=name):
                model = _open(raw, name)
                self.assertEqual(set(model.components), {"P5", "P5@BOTTOM"})
                self.assertEqual(model.components["P5"].device, "Socket")
                self.assertEqual(model.components["P5@BOTTOM"].layer, "BOTTOM")
                self.assertEqual(model.shapes["P5"].pins, [("A", 1, 0), ("C", 0, 0)])
                self.assertEqual(model.shapes["P5"].bbox(), (0, -1, 2, 1))
                self.assertEqual(model.signals, {"SIG": [("P5", "A")],
                                                 "GND": [("P5@BOTTOM", "B")]})
                self.assertEqual(model.outline_segments, [((0, -10), (0, 10))])
                self.assertIsNone(model._topology)

    def test_bottom_placement_mirrors_before_rotation(self):
        raw, pos = _board()
        raw[pos[62] + 2] = 1
        struct.pack_into("<i", raw, pos[62] + 24, 90000)
        model = _open(raw)
        self.assertEqual(model.components["P5"].layer, "BOTTOM")
        self.assertEqual(model.components["P5@TOP"].layer, "TOP")
        self.assertEqual(model.components["P5"].rotation, 90)
        self.assertEqual(model.shapes["P5"].pins[0], ("A", -1, 0))
        self.assertEqual(model.shapes["P5"].bbox(), (-2, -1, 0, 1))
        pin = model.topology.pads[0]
        self.assertEqual((pin.x, pin.y, pin.layer), (10, -3, "BOTTOM"))

    def test_explicit_via_and_isolated_opposite_face(self):
        raw, _ = _board()
        graph = _open(raw).topology
        self.assertEqual(len(graph.vias), 1)
        self.assertEqual(len(graph.connected_pads(0)), 3)
        self.assertEqual(graph.connected_pads(1), [1])
        self.assertEqual(graph.net_name(graph.net_at(11, -2, "BOTTOM", 0)), "GND")
        self.assertEqual(len(graph.components_for_net(graph.net_id_by_name("SIG"))), 1)
        self.assertEqual([s.layer for s in graph.segments], ["TOP", "INNER_2"])
        self.assertEqual(graph.segments[0].width, 0.5)
        self.assertAlmostEqual(graph.segments[1].x2, 3098 / 254)
        tip = graph.segments[1]
        self.assertEqual(graph.net_at(tip.x2, tip.y2, tip.layer, 0), tip.net_id)

    def test_mobile_bridge_and_stack_order(self):
        raw, _ = _board()
        with patch.dict(board_export._STATE), patch.object(
            Path, "open", side_effect=lambda *a, **kw: BytesIO(raw),
        ):
            board = json.loads(board_export.open_board("test.brd"))
            self.assertTrue(board["ok"], board)
            self.assertTrue(board["meta"]["traces_available"])
            self.assertEqual(board["components"][0]["pins"][1]["net"], -1)
            traces = json.loads(board_export.load_traces())
        self.assertTrue(traces["ok"], traces)
        self.assertFalse(traces["synthetic"])
        self.assertEqual(traces["layers"], ["TOP", "BOTTOM", "INNER_1", "INNER_2"])
        self.assertEqual(traces["segments"]["layer"], [0, 3])
        sig = board["nets"].index("SIG")
        self.assertEqual(traces["segments"]["net"], [sig, sig])
        self.assertEqual(traces["vias"]["net"], [sig])

    def test_corrupt_boards_raise_instead_of_guessing(self):
        raw, pos = _board()
        for field, value in [
            (0x194, 0xffffffff), (0x198, 4), (0x14, 0xffffffff),
            (0x26c, 0), (0xf8, 0), (pos[17], 0xff), (pos[17] + 8, 17),
            (pos[71] + 20, 71), (pos[72] + 24, 0), (pos[73] + 32, 25),
            (pos[42] + 12, 26), (pos[34] + 4, 33), (pos[55] + 36, 33),
            (pos[81], 0x04060005), (pos[82] + 12, 86), (pos[87] + 8, 87),
        ]:
            with self.subTest(offset=field):
                bad = bytearray(raw)
                struct.pack_into("<I", bad, field, value)
                with self.assertRaisesRegex(ValueError, "Allegro BRD"):
                    allegro_parser.parse(bytes(bad))
        for size in (4, 0x1200, len(raw) - 1):
            with self.assertRaisesRegex(ValueError, "Allegro BRD"):
                _open(raw[:size])

    def test_skip_unused_records_by_length(self):
        raw, pos = _board()
        # Property payload contains a false component header. The next
        # constraint record uses a byte count rather than an object ID.
        prop = struct.pack("<IIIHH", 3, 500, 0, 0x468, 9) + bytes.fromhex(
            "07 00 00 00 53 00 00 00 00 00 00 00")
        constraint = struct.pack("<III", 0x21, 12, 501)
        raw[pos[17]:pos[17]] = prop + constraint
        struct.pack_into("<I", raw, 0x20, len(raw))
        count = struct.unpack_from("<I", raw, 0x14)[0]
        struct.pack_into("<I", raw, 0x14, count + 2)
        self.assertEqual(len(_open(raw).components), 2)
        struct.pack_into("<I", raw, pos[17] + len(prop) + 4, 0)
        with self.assertRaisesRegex(ValueError, "bad record length"):
            _open(raw)

    def test_conflicting_units_rejected(self):
        raw, _ = _board()
        summary = b"Units: Mils\r\n"
        raw.extend(struct.pack("<II", 0x3b, len(summary)))
        raw.extend(b"_QuickViewText".ljust(168, b"\0") + summary)
        struct.pack_into("<I", raw, 0x20, len(raw))
        with self.assertRaisesRegex(ValueError, "metric"):
            _open(raw)

    def test_ascii_formats_still_load(self):
        legacy = b"var_data: 0 1 1 0\r\nFormat:\r\nParts:\r\nD8 0 1\r\nPins:\r\n1 2 0 1 N\r\n"
        modern = b"BRDOUT: 0 2 2\nNETS: 1\n1 N\nPARTS: 1\nD8 0 0 2 2 1 1\nPINS: 1\n1 2 1 1\n"
        for name, raw in (("x.brd", legacy), ("x.brd", modern),
                          ("x.bv", modern), ("x.brd2", modern)):
            with self.subTest(name=name):
                self.assertEqual(_open(raw, name).signals, {"N": [("D8", "1")]})
