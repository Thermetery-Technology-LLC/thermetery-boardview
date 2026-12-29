# SPDX-License-Identifier: LGPL-3.0-or-later
# Copyright (C) 2026 Thermetery Technology LLC

"""Read the metric Allegro 16.6 binary layout observed in issue #28.

Independently inferred from the submitted board, with its BOM, schematic
and length report as checks. No external parser, source or format tables.
The IDs in this format are opaque references, *not* file offsets. Walk
record boundaries once, then resolve references by ID and expected type.
Only straight copper routes are supported. Plane fills aren't routes.
"""

from functools import partial
import math
import struct

from .gencad_parser import BoardModel, Component, Shape

# 10,000 database units per mm / (1000 mils per 25.4 mm).
_PER_MIL = 254
MAGIC = b"\x03\x15\x13\x00"
_STRINGS = 0x1200
_LINE = (0x15, 0x16, 0x17)
_INDEXED = {0x04, 0x05, 0x06, 0x07, 0x0d, *_LINE, 0x1b,
            0x1c, 0x28, 0x2d, 0x32, 0x33}

# Serialized lengths in bytes, including the tag. Even unused drawing and
# constraint records must be skipped exactly to reach the next object.
_FIXED = {
    0x01: 80, 0x04: 20, 0x05: 60, 0x06: 36, 0x07: 40, 0x08: 24,
    0x09: 44, 0x0a: 68, 0x0c: 56, 0x0d: 40, 0x0e: 60, 0x0f: 56,
    0x10: 32, 0x11: 24, 0x12: 28, 0x14: 32, 0x15: 40, 0x16: 40,
    0x17: 40, 0x1b: 56, 0x1d: 984, 0x1e: 24, 0x1f: 2272,
    0x23: 84, 0x24: 52, 0x26: 20, 0x28: 68, 0x2b: 72, 0x2c: 36,
    0x2d: 64, 0x2e: 36, 0x30: 44, 0x32: 76, 0x33: 72, 0x34: 32,
    0x35: 124, 0x39: 60, 0x3a: 16,
}
_TABLE_STRIDE = {2: 100, 3: 32, 6: 208, 8: 32, 11: 1016, 15: 20}


def _align(n):
    return (n + 3) & ~3


class _Board:
    def __init__(self, data):
        self.data = data
        if len(data) < _STRINGS or not data.startswith(MAGIC):
            raise ValueError("truncated or unknown header")
        if self.u32(0x20) != len(data):
            raise ValueError("file length differs from header")
        if not data.startswith(b"allv16-6", 0xf8):
            raise ValueError("unsupported version (expected 16.6)")
        self.layers = self.u32(0x450)
        if not 2 <= self.layers <= 256:
            raise ValueError("invalid copper layer count")
        # The verified layout uses four fractional places in millimetres.
        if self.u16(0x16e) != 4 or self.u32(0x26c) != 10000:
            raise ValueError("unsupported coordinate precision")

        self.strings = {}
        self.objects = {}
        self._index()

    def u16(self, p):
        return struct.unpack_from("<H", self.data, p)[0]

    def u32(self, p):
        return struct.unpack_from("<I", self.data, p)[0]

    def _size(self, p):
        tag = self.data[p]
        if tag in _FIXED:
            return _FIXED[tag]
        if tag == 0x03:  # Property: scalar or length-prefixed data.
            kind = self.data[p + 12]
            if kind in (0x64, 0x66, 0x67, 0x6a):
                return 20
            if kind == 0x69:
                return 24
            if kind in (0x65, 0x68, 0x6e, 0x6f):
                return 16 + _align(self.u16(p + 14))
        if tag == 0x1c:  # Padstack, three additional 28-byte slots per layer.
            count = self.u16(p + 50)
            if 1 <= count <= self.layers:
                return 392 + 84 * count
        if tag == 0x21:
            return self.u32(p + 4)
        if tag == 0x2a:
            return 8 + 12 * self.u16(p + 2)
        if tag == 0x31:
            return 24 + _align(self.u16(p + 22))
        if tag == 0x36:
            stride = _TABLE_STRIDE.get(self.u16(p + 2))
            if stride:
                return 28 + stride * self.u32(p + 12)
        if tag == 0x37:
            return 28 + 4 * self.u32(p + 16)
        if tag == 0x38:
            return 32 + _align(2 * self.u16(p + 28))
        if tag == 0x3c:
            return 12 + 4 * self.u32(p + 8)
        raise ValueError(f"unsupported record {tag:#04x} at {p:#x}")

    def _index(self):
        data = self.data
        total, count = self.u32(0x14), self.u32(0x194)
        p = _STRINGS
        end = p + self.u32(0x198)
        if end > len(data) or count > total or count * 8 > end - p:
            raise ValueError("invalid string table bounds")
        for _ in range(count):
            key = self.u32(p)
            stop = data.find(b"\0", p + 4, end)
            if stop < 0 or key in self.strings:
                raise ValueError("invalid string table entry")
            self.strings[key] = data[p + 4:stop].decode("latin-1")
            p = _align(stop + 1)
        if p != end or (total - count) * 8 > len(data) - p:
            raise ValueError("inconsistent object count")

        for _ in range(total - count):
            size = self._size(p)
            if size < 8 or size % 4 or p + size > len(data):
                raise ValueError(f"bad record length at {p:#x}")
            # Only index records consumed below. The drawing and table
            # records include other header shapes with no ID at +4.
            if data[p] in _INDEXED:
                key = self.u32(p + 4)
                if not key or key in self.objects:
                    raise ValueError(f"invalid object ID at {p:#x}")
                self.objects[key] = p
            p += size
        if self.u32(p) != 0x27:
            raise ValueError("missing end of object stream")
        # The precision fields alone need not distinguish mm from mils.
        # Reject contradictory units in the optional board summary.
        summary = data.find(b"_QuickViewText\0", p)
        if summary >= 0:
            start = summary + 168
            end = start + self.u32(summary - 4)
            if end > len(data):
                raise ValueError("truncated board summary")
            for line in data[start:min(end, start + 4096)].splitlines():
                if line.startswith(b"Units:") and line[6:].strip() != b"Millimeters":
                    raise ValueError("only metric boards are supported")

    def ref(self, key, *tags):
        p = self.objects.get(key)
        if p is None or self.data[p] not in tags:
            raise ValueError(f"invalid object reference {key:#x}")
        return p

    def text(self, field):
        key = self.u32(field)
        if key not in self.strings:
            raise ValueError(f"invalid string reference {key:#x}")
        return self.strings[key]

    def chain(self, first, owner, link, *tags):
        """Linked lists end with the owner's ID, or zero for an empty list."""
        key = self.u32(first)
        if not key:
            return
        seen = set()
        while key != owner:
            if key in seen:
                raise ValueError(f"cycle in list at {first:#x}")
            seen.add(key)
            p = self.ref(key, *tags)
            yield p
            key = self.u32(p + link)

    def net(self, p):
        # Several disconnected copper groups can belong to the same net.
        # Group +8 is the sibling link. Only +12 always names the parent.
        group = self.u32(p + 12)
        if not group:
            return ""
        link = self.ref(group, 0x04)
        net = self.ref(self.u32(link + 12), 0x1b)
        return self.text(net + 12)

    def placements(self):
        for device in self.chain(0x48, self.u32(0x44), 8, 0x06):
            package = self.text(device + 16)
            name = self.text(device + 12)
            for part in self.chain(device + 20, self.u32(device + 4), 8, 0x07):
                placement = self.u32(part + 12)
                if not placement:  # Logical part with no physical location.
                    continue
                pos = self.ref(placement, 0x2d)
                if self.u32(pos + 12) != self.u32(part + 4):
                    raise ValueError("mismatched component placement")
                yield self.text(part + 20), pos, package, name

    def contacts(self, pos, bottom):
        placement = self.u32(pos + 4)
        seen = set()
        for pin in self.chain(pos + 40, placement, 20, 0x32):
            if self.u32(pin + 24) != placement:
                raise ValueError("wrong pin owner")
            definition = self.ref(self.u32(pin + 32), 0x0d)
            number = self.text(definition + 8)
            if not number or number in seen:
                raise ValueError(f"missing or duplicate pin number {number!r}")
            seen.add(number)
            dx, dy = struct.unpack_from("<ii", self.data, definition + 16)
            # Mirror footprint-local X before rotating. The anchor can
            # differ from the centre of an asymmetric copper rectangle.
            if bottom:
                dx = -dx
            stack = self.ref(self.u32(definition + 24), 0x1c)
            face = self.data[stack + 3]
            if face not in (0, self.layers - 1) or self.u16(stack + 50) != 1:
                raise ValueError("unsupported component pad stack")
            yield bottom ^ bool(face), number, dx, dy, self.net(pin), stack

    def pad_bounds(self, stack, dx, dy, bottom):
        # Use copper extent for hit testing. The centre-to-centre span
        # alone collapses a long row of edge fingers into a thin line.
        w, h, ox, oy = struct.unpack_from("<iiii", self.data, stack + 92)
        if w < 0 or h < 0:
            raise ValueError("invalid pad dimensions")
        cx, cy = dx + (-ox if bottom else ox), dy + oy
        return cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2

    def components(self, model):
        pads = []
        for ref, pos, package, name in self.placements():
            angle, x, y = struct.unpack_from("<iii", self.data, pos + 24)
            rotation = angle / 1000
            bottom = bool(self.data[pos + 2] & 1)
            theta = math.radians(rotation)
            ct, st = math.cos(theta), math.sin(theta)
            sides = {}
            for back, number, dx, dy, net, stack in self.contacts(pos, bottom):
                sides.setdefault(back, []).append((number, dx, dy, net, stack))

            # A Component has one layer. Keep opposite edge fingers
            # separately selectable even when their XYs coincide.
            for back, pins in sides.items():
                layer = "BOTTOM" if back else "TOP"
                key = ref if back == bottom or len(sides) == 1 else f"{ref}@{layer}"
                if not ref or key in model.components:
                    raise ValueError(f"missing or duplicate reference {key!r}")
                shape = Shape(name=key)
                bounds = []
                for number, dx, dy, net, stack in pins:
                    shape.pins.append((number, dx / _PER_MIL, dy / _PER_MIL))
                    bounds.append(self.pad_bounds(stack, dx, dy, bottom))
                    if net:  # Distinct unnamed contacts are not one common net.
                        model.signals.setdefault(net, []).append((key, number))
                        pads.append((x + round(dx * ct - dy * st),
                                     y + round(dx * st + dy * ct), net, layer))
                left, low, right, high = zip(*bounds)
                shape.bbox_override = (
                    min(left) / _PER_MIL, min(low) / _PER_MIL,
                    max(right) / _PER_MIL, max(high) / _PER_MIL,
                )
                model.shapes[key] = shape
                model.components[key] = Component(
                    refdes=key, x=x / _PER_MIL, y=y / _PER_MIL, layer=layer,
                    rotation=rotation, shape=key, device=name,
                    props={"Package": package, "Reference": ref},
                )
        if not model.components:
            raise ValueError("no placed components with pins")
        return pads

    def lines(self, p, field):
        owner = self.u32(p + 4)
        for line in self.chain(p + field, owner, 8, *_LINE):
            if self.u32(line + 12) != owner:
                raise ValueError("wrong line owner")
            yield struct.unpack_from("<iiiii", self.data, line + 20)

    def build(self):
        model = BoardModel()
        pads = self.components(model)
        segments, vias, outline = [], [], []
        has_fills = False
        for p in self.objects.values():
            tag = self.data[p]
            if tag == 0x05 and self.data[p + 2] == 6:
                layer = self.data[p + 3]
                if layer >= self.layers:
                    raise ValueError("route layer outside stack")
                name = self.net(p)
                if name:
                    model.signals.setdefault(name, [])
                    for width, x1, y1, x2, y2 in self.lines(p, 48):
                        segments.append((x1, y1, x2, y2, width, name, layer))
            elif tag == 0x33:
                stack = self.ref(self.u32(p + 36), 0x1c)
                if self.data[stack + 3] or self.u16(stack + 50) != self.layers:
                    raise ValueError("only through vias are supported")
                name = self.net(p)
                if name:
                    model.signals.setdefault(name, [])
                    x, y = struct.unpack_from("<ii", self.data, p + 24)
                    vias.append((x, y, name))
            elif tag == 0x28 and self.data[p + 2] == 6:
                has_fills = True
            elif tag == 0x28 and self.data[p + 2:p + 4] == b"\x01\xfd":
                # Use the placed outline, not its local library copy.
                parent = self.objects.get(self.u32(p + 12))
                if parent is not None and self.data[parent] == 0x2d:
                    for _, x1, y1, x2, y2 in self.lines(p, 32):
                        outline.append(((x1 / _PER_MIL, y1 / _PER_MIL),
                                        (x2 / _PER_MIL, y2 / _PER_MIL)))
        model.outline_segments = outline
        if has_fills:
            model.warnings = [
                "Copper fills are omitted. Connections through planes may appear open."
            ]
        if segments or vias:
            model._topology_loader = partial(
                _topology, pads, vias, segments, self.layers,
            )
        return model


def parse(data: bytes) -> BoardModel:
    """Read a binary BRD, reporting malformed and unsupported layouts explicitly."""
    try:
        return _Board(data).build()
    except (IndexError, struct.error) as exc:
        raise ValueError("Allegro BRD: truncated record") from exc
    except ValueError as exc:
        raise ValueError(f"Allegro BRD: {exc}") from exc


def _topology(pads, vias, segments, layer_count):
    """Join exact database coordinates before converting geometry to mils."""
    from ..tvw_topology import (
        Pad, Segment, TraceGraph, UnionFind, Via, _layer_names_for_regions,
    )

    names = _layer_names_for_regions(layer_count)
    # The file counts down the stack. The viewer puts the two faces first.
    layers = ["TOP", *names[2:], "BOTTOM"]
    graph = TraceGraph(_layer_names=names, endpoint_tol=1)
    net_ids = {"": 0}
    nodes = {}

    # The TVW builder infers vias and propagates nets by proximity. Here
    # both are explicit, and different nets can share the same XY.
    def node(x, y, net, layer):
        key = (x, y, net, layer)
        if key not in nodes:
            nodes[key] = len(nodes)
            graph._node_xy.append((x / _PER_MIL, y / _PER_MIL))
            graph._node_net.append(net)
            graph._node_layer.append(layer)
        return nodes[key]

    def pad(x, y, net, layer):
        pid = len(graph.pads)
        graph.pads.append(Pad(pid, x / _PER_MIL, y / _PER_MIL, net, layer, 0, 0))
        graph._pad_node[pid] = node(x, y, net, layer)
        return pid

    for x, y, name, layer in pads:
        pad(x, y, net_ids.setdefault(name, len(net_ids)), layer)
    for x, y, name in vias:
        net = net_ids.setdefault(name, len(net_ids))
        graph.vias.append(Via(len(graph.vias), x / _PER_MIL, y / _PER_MIL, net,
                              pad(x, y, net, "TOP"), pad(x, y, net, "BOTTOM")))
    for sid, (x1, y1, x2, y2, width, name, index) in enumerate(segments):
        net = net_ids.setdefault(name, len(net_ids))
        layer = layers[index]
        graph.segments.append(Segment(
            sid, x1 / _PER_MIL, y1 / _PER_MIL, x2 / _PER_MIL, y2 / _PER_MIL,
            net, layer, width / _PER_MIL,
        ))
        graph._seg_nodes[sid] = node(x1, y1, net, layer), node(x2, y2, net, layer)

    graph.net_names = list(net_ids)
    graph._uf = UnionFind(len(nodes))
    for a, b in graph._seg_nodes.values():
        graph._uf.union(a, b)
    for via, (x, y, _) in zip(graph.vias, vias):
        top = graph._pad_node[via.top_pad_id]
        for layer in names[1:]:
            other = nodes.get((x, y, via.net_id, layer))
            if other is not None:
                graph._uf.union(top, other)
    graph._via_count = len(graph.vias)
    return graph
