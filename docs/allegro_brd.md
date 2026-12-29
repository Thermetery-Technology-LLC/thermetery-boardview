# Allegro binary BRD import

This reader targets the metric Allegro 16.6 layout observed in
[issue #28](https://github.com/Thermetery-Technology-LLC/thermetery-boardview/issues/28).
The same extension also covers two ASCII boardview formats. The loader
checks the binary signature before decoding text, so existing ASCII
BRD, BRD2 and BV files keep their original parsers.

## Provenance

The format observations came from the issue's binary board and its
accompanying data. The checklist identifies 16.6. The embedded board
summary, BOM, schematic and trace length workbook provide independent
checks on units, placements, net labels and routing. The implementation
uses Python's standard library and Thermetery's existing model and graph.
No other reader's code or format tables were consulted or ported.
The regression tests construct a small fictional board in memory.
Keep the issue attachment and any exports of its contents outside Git.

## Reading this layout

* The four signature bytes are `03 15 13 00`. The version string starts
  with `allv16-6` at `0xf8`. The file size is at `0x20`. The tested
  coordinate scale is 10,000 units per millimetre, or 254 per mil.
  The precision fields must match. If the optional summary specifies
  another unit, the reader rejects the file.
* Integers are little-endian. At `0x1200`, each string has a 32-bit ID
  followed by a zero-terminated value padded to a four-byte boundary.
  The count and byte length at `0x194` and `0x198` locate the first object.
  The total at `0x14` includes the strings. Walking the remaining records
  by size ends at marker `0x27`. Unknown layouts fail explicitly.
* IDs are opaque. Follow the device list at `0x48` to its sentinel at
  `0x44`. A device (`06`) links to references (`07`). Only references
  with a physical placement (`2d`) contribute parts. Each placed contact
  (`32`) links to a pin definition (`0d`) and from there to a padstack
  (`1c`). Mirror local X for a bottom placement before applying rotation.
  Keep the connection anchor distinct from an offset copper rectangle.
* Contacts, routes and vias point to groups (`04`). A group's parent
  at +12 identifies the net (`1b`). Its +8 link can point to another
  group. Leave unnamed contacts unassigned. Each viewer component has
  one side, so a two-sided connector has its original reference on the
  primary side and an `@BOTTOM` or `@TOP` suffix on the opposite side.
* Follow each copper route (`05`) to its lines (`15`, `16`, `17`).
  Join exact database coordinates within a layer and net. Through vias
  (`33`) join matching endpoints across layers. Keep fractional mils
  for the renderer. The placed board contour (`28`) supplies the bounds.

## Limits and verification

Only this layout has been verified. Different file versions, record
variants, curved routes, through-hole component stacks and blind or
buried vias need separate evidence. The reader omits copper fills and
warns when present. A gap across a plane does not establish a broken net.

Run the synthetic cases with
`python -m unittest discover -s tests -p test_allegro_parser.py`.
For a local copy of the issue board, run
`python -m src.viewer --smoke-test path/to/board.brd` and check the
mobile bridge with `board_export.open_board` followed by
`board_export.load_traces`.

| Check on the issue attachment | Expected |
| --- | --- |
| Placed references | 155, with 156 viewer entries after splitting J1 |
| Pins | 1,329 total, 1,271 named connections and 58 unassigned |
| Named nets | 246 |
| Routing | 13,667 straight segments and 974 through vias |
| Layer list | TOP, BOTTOM and six inner layers, including layers without tracks |
| Outline | 113 segments, 133.35 × 31.25 mm |

C55 has a BOM entry and no board placement. The board connects U19 pin 7
to VSS while the printed schematic marks it NC. The import preserves
the board data in both cases.
