# Lane SE: south-end structure (2026-12-27)

Client: the library alcove outline is right (the basement mirrors the twin, the bathroom above does not); correct the
beams, add the lift-corner column and lower the alcove ceiling. Source: `structural.dwg`, January 2018, sheet 3.

| Item | Before | Now |
|---|---|---|
| Party beam, living / alcove | 250 x 600, stopped at x 19604 | `beam-0-party` 120 x 700, lift-corner column to rear column |
| Beam across the middle of the alcove (e2) | 250 x 600 | removed, not on the drawing |
| Rear cross-beam (e4) | 250 x 600 at x 22074..22324 | `beam-0-core-rear` 120 x 600 at x 21980..22100 |
| Lift-end beam | none | `beam-0-core-lift` 120 x 600 |
| Lift-corner column | none | `column-lift` 300 x 600 |
| Alcove ceiling | 2.70 m | 2.35 m, `villa_lighting.ROOM_CEILING` |

Placement: the drawing is 292 mm longer than the CAD; its rear bay is slid onto the CAD rear face.
Soffits assume the modelled 3.0 m storey: party beam 2.30 m, rear cross-beam 2.40 m.

Not changed: the beams of the storeys above (the 2018 set shows the same layout there), the beams near the stair, and the
strip between the alcove's rear wall and the en-suite above, which has no roof slab in the model.

Receipts: only `architecture` changed (178 faces removed, 178 added, all attributed); 11 individual + joint reviews, 0
findings (`knowledge/approvals-review/evidence-se/`). Exposure records re-measured: `SE-measure-prod-1`, `SE-measure-set-2`.
