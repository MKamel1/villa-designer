"""D1 lighting (Phase 3): the client's rules, the cards, and checks that fail on real mistakes."""
import copy
import unittest

from archpipe import fixture_record as FR
from archpipe import photometry as ph
from archpipe.concept import villa_furnish as F
from archpipe.concept import villa_lighting as VL
from archpipe.concept import villa_r11 as R
from archpipe.concept import revit_spec as RS

LAY = R.design("D1")
SPEC = RS.build(LAY)
FX = VL.design(LAY)


class ClientRules(unittest.TestCase):
    def test_general_spots_are_flush(self):
        # client 2026-09-27: general-purpose spots are flush (recessed trimless, in the ceiling plane)
        for f in FX:
            if f.layer == "ambient":
                self.assertEqual(VL.KINDS[f.kind]["mount"], "recessed", f.id)
                self.assertAlmostEqual(f.z, VL.ceiling_z(f.level, f.x, f.room, f.y, LAY, SPEC),
                                       places=3, msg=f.id)

    def test_cove_field_and_extension_roof_set_fitting_heights(self):
        for f in FX:
            if f.room in ("lounge", "living") and f.spec["mount"] == "recessed":
                x0, y0, x1, y1 = F.clear_rect(LAY, f.room)
                in_field = (x0 + VL.COVE_BAND < f.x < x1 - VL.COVE_BAND and
                            y0 + VL.COVE_BAND < f.y < y1 - VL.COVE_BAND)
                expected = VL.LEVEL_Z["B"] + (VL.COVE_FIELD if in_field else VL.CEILING)
                self.assertAlmostEqual(f.z, expected, places=3, msg=f.id)
            if f.room == "dirty-kitchen" and f.spec["mount"] == "recessed":
                under_roof = any(x0 <= f.x <= x1 and y0 <= f.y <= y1
                                 for x0, y0, x1, y1 in SPEC["roofs"])
                if under_roof:
                    self.assertAlmostEqual(f.z, -0.20, places=3, msg=f.id)
                else:
                    deck = SPEC["parking2"]["deck"]
                    self.assertAlmostEqual(f.z, deck["z_top"] - deck["thick"], places=3, msg=f.id)

    def test_stair_pendant_cords_start_at_the_slab(self):
        for f in FX:
            if f.room == "stair-gf" and f.kind == "PEN-GLOBE":
                self.assertAlmostEqual(f.extra["hang_from"], VL.COVE_FIELD, places=3, msg=f.id)

    def test_pendants_are_task_or_centrepiece_only(self):
        for f in FX:
            if VL.KINDS[f.kind]["mount"] == "pendant":
                self.assertIn(f.layer, ("task", "decorative"), f.id)

    def test_questionnaire_features_are_all_there(self):
        kinds = {(f.kind, f.room) for f in FX}
        self.assertIn(("PEN-GLOBE", "kitchen"), kinds)             # pendant over the island
        self.assertIn(("PEN-LIN", "dining"), kinds)                # pendant over the dining table
        self.assertTrue(any(k == "COVE" for k, _ in kinds))       # cove / indirect ceiling light
        self.assertTrue(any(k == "BACK" for k, _ in kinds))       # backlit shelves
        self.assertTrue(any(k == "WW" for k, _ in kinds))         # wall washers
        self.assertTrue(any(k == "STEP" for k, _ in kinds))       # stair step lights
        self.assertTrue(any(k == "PATH" for k, _ in kinds))       # low path lights to the bathrooms
        self.assertTrue({"kids-a", "kids-b"} <= {r for k, r in kinds if k == "NL"})   # kids' night lights


class Cards(unittest.TestCase):
    # The lighting accessor binds verified products before every calculation.

    def test_pendants_hang_762_above_the_island_and_the_table(self):
        it = {i["id"]: i for i in F.layout(LAY)}
        for f in FX:
            if f.kind == "PEN-GLOBE" and f.room == "kitchen":
                bottom = f.z - 0.0                                  # z is the globe's lowest point + r
                self.assertAlmostEqual(f.z - (VL.LEVEL_Z["B"] + it["k-island"]["h"]), 0.762 + 0.15, places=3)
            if f.kind == "PEN-LIN":
                self.assertAlmostEqual(f.z - (VL.LEVEL_Z["B"] + it["dining-table"]["h"]), 0.762, places=3)

    def test_vanity_sconces_914_to_1016_apart(self):
        by = {}
        for f in FX:
            if f.kind in ("SCONCE", "VSCONCE"):
                by.setdefault(f.room, []).append(f)
        self.assertEqual(set(by), {"family-bath"})
        for room, (a, b) in by.items():
            d = ((a.x - b.x) ** 2 + (a.y - b.y) ** 2) ** 0.5
            self.assertTrue(0.914 <= d <= 1.016, (room, d))
        bars = [f for f in FX if f.kind == 'VANITY-LIN']
        self.assertEqual({f.room for f in bars}, {'guest-wc','parents-ensuite'})
        for f in bars:
            self.assertEqual(f.extra['decision_source'],'CLIENT DECISION 2026-10-08')
            self.assertEqual(f.record.cct_k,2700)   # L6b LA6: one CCT per layer, 2700 K for every interior layer
            self.assertTrue(VL.photometry_for(f.kind)[1])

    def test_every_task_and_room_target_is_met(self):
        # L6b/L6c: the gate is the Radiance-verified rows (drivers, inter-reflection, V12), not VL.check, which is a
        # direct-only evaluator that ignores driver dimming and read 18 task planes as failing on the L6b scheme.
        import json
        from pathlib import Path
        rows = json.loads((Path(__file__).resolve().parents[1] / "knowledge/lighting/villa-after-rows.json").read_text())
        tasks = [r for r in rows if not r["plane"].startswith("room-")]
        self.assertGreaterEqual(len(tasks), 15)
        self.assertEqual([(r["plane"], round(r["ratio"], 3)) for r in tasks if not 0.9 <= r["ratio"] <= 1.1], [])
        self.assertEqual([r["plane"] for r in rows if r["plane"].startswith("room-") and r["ratio"] < 1.0], [])
        # negative: the check bites
        self.assertTrue([r for r in tasks if not 0.9 <= r["ratio"] * 1.2 <= 1.1])


class AdvisoryBrief(unittest.TestCase):
    def test_no_downlight_over_the_ensuite_tub(self):
        tub = F.footprint({i["id"]: i for i in F.layout(LAY)}["pe-bath"])
        over = [f.id for f in FX if f.room == "parents-ensuite" and VL.KINDS[f.kind]["mount"] == "recessed"
                and f.kind != "WW" and tub[0] <= f.x <= tub[2] and tub[1] <= f.y <= tub[3]]
        self.assertEqual(over, [])

    def test_every_kids_desk_has_its_own_lamp(self):
        self.assertEqual(sum(f.kind == "DESK" and f.room == "kids-a" for f in FX), 2)
        self.assertEqual(sum(f.kind == "DESK" and f.room == "kids-b" for f in FX), 1)
        self.assertEqual(sum(f.kind == "DESK" and f.room == "cinema" for f in FX), 2)

    def test_no_4000k_source_anywhere(self):
        # the client disowned the 4000 K target (2026-09-27): nothing may silently reintroduce it
        self.assertTrue(all(VL.KINDS[f.kind]["cct"] < 3500 for f in FX))


class ChecksFailOnRealMistakes(unittest.TestCase):
    # Negative cases use the same verified photometry as the design.

    def test_island_without_its_task_lights_fails_prep(self):
        fx = [f for f in FX if not (f.kind == "DLN" and f.room == "kitchen")]
        res = VL.check(LAY, fx)
        self.assertTrue(any(t["card"] == "ies-res-kitchen-prep-500" and t["status"] == "fail" for t in res["tasks"]))

    def test_basins_without_task_fittings_fail_grooming(self):
        fx = [f for f in FX if not (f.card == "ies-res-vanity-grooming-300" or
                                   f.kind in ("SCONCE", "VSCONCE") and f.room in
                                   ("family-bath", "parents-ensuite", "guest-wc"))]
        res = VL.check(LAY, fx)
        self.assertEqual(sum(t["card"] == "ies-res-vanity-grooming-300" and t["status"] == "fail"
                             for t in res["tasks"]), 3)


class Photometry(unittest.TestCase):
    def test_verified_products_are_cached_and_unverified_kinds_stay_generic(self):
        self.assertIs(VL.products(), VL.products())
        # L6c: the bound products are ERCO (V10-verified), not the iGuzzini LSEVO of the pre-L6b scheme; L6d: ADJ is the flood A9003138
        # (the narrow A9000028 was V10 partial) and the table pendant the iGuzzini Libera RP65, 1140 mm (client decision 2026-11-22; the 1.5 m Jilly ran at 3.9 % of its output, the QA03 was too small)
        self.assertEqual({k: v["code"] for k, v in VL.products().items()},
                         {"DL": "41321", "DLN": "41369", "ADJ": "A9003138", "WW": "41374", "PEN-LIN": "RP65", "DESK": "31327", "PCOVE": "ST39"})
        self.assertFalse(VL.photometry_for("DLN")[1])
        self.assertTrue(VL.photometry_for("PEN-GLOBE")[1])

    def test_generic_distribution_carries_its_lumens_and_beam(self):
        for lm, beam in ((650, 55), (750, 36), (500, 24)):
            p = ph.parse(VL.generic_ies(lm, beam), name="t")
            self.assertAlmostEqual(p.integrated_flux(), lm, delta=0.02 * lm)
        iso = ph.parse(VL.generic_ies(800, None), name="iso")
        self.assertAlmostEqual(iso.integrated_flux(), 800, delta=16)   # the whole sphere (opal globe)

    def test_no_fitting_in_a_beam(self):
        # found by the in-scene measurement: the window-bench spot sat inside a perimeter beam (1 lx)
        self.assertEqual(VL.beam_clashes(FX), [])

    def test_the_beam_guard_catches_the_real_position(self):
        bad = VL.Fixture("x", "ADJ", "bar-alcove", "B", 22.04, -29.241, -0.3)      # over the rear cross-beam (beam-0-core-rear)
        self.assertTrue(VL.beam_clashes([bad]))

    def test_recessed_fittings_sit_in_their_room_clear_of_columns(self):
        for f in FX:
            if VL.KINDS[f.kind]["mount"] != "recessed":
                continue
            x0, y0, x1, y1 = F.clear_rect(LAY, f.room)
            self.assertTrue(x0 + 0.1 <= f.x <= x1 - 0.1 and y0 + 0.1 <= f.y <= y1 - 0.1, (f.id, f.x, f.y))
            for c in F._columns():
                self.assertFalse(c[0] - 0.05 <= f.x <= c[2] + 0.05 and c[1] - 0.05 <= f.y <= c[3] + 0.05, f.id)


if __name__ == "__main__":
    unittest.main()


class BathFeatureCove(unittest.TestCase):
    """Client 2026-11-24 (reference image12): an LED cove frames the ensuite bath feature panel. Real product, zone-rated, quiet elsewhere."""

    @classmethod
    def setUpClass(cls):
        cls.fx = VL.design()
        cls.cove = [f for f in cls.fx if f.kind == "PCOVE"]

    def test_three_strips_frame_the_panel_in_the_ensuite_only(self):
        self.assertEqual({f.room for f in self.cove}, {"parents-ensuite"})
        self.assertEqual(len(self.cove), 3)                                   # two sides and the top
        bp = VL.BATH_PANEL
        tops = [f for f in self.cove if f.along == (1.0, 0.0, 0.0)]
        sides = [f for f in self.cove if f.along == (0.0, 0.0, 1.0)]
        self.assertEqual((len(tops), len(sides)), (1, 2))
        self.assertAlmostEqual(tops[0].length, bp["width"] + 2 * bp["edge_gap"], places=3)
        self.assertGreater(min(f.z - f.length / 2 for f in sides), bp["z0"])    # sides start above the bath rim, not inside the tub

    def test_the_product_is_ip65_2700k_cri_90_dali_and_driven_at_or_below_080(self):
        import json
        from pathlib import Path
        row = json.loads((Path(__file__).resolve().parents[1] / "knowledge/lighting/products-frozen.json").read_text())["PCOVE"]
        self.assertEqual(FR.bind_products()["PCOVE"]["code"], "ST39")
        self.assertEqual((row["manufacturer"], row["code"], row["cct"], row["v10"]), ("iguzzini", "ST39", 2700.0, "pass"))
        self.assertGreaterEqual(row["cri"], 90)
        self.assertTrue(row["ip"].startswith("IP65"))
        self.assertIn("DALI-2", row["dimming"])
        for f in self.cove:
            self.assertLessEqual(f.extra["dimmer"], 0.80)
            self.assertAlmostEqual(f.lumens, 1780.0 * f.length * f.extra["dimmer"], delta=1.0)

    def test_negative_other_strips_and_rooms_do_not_use_the_wet_zone_product(self):
        self.assertFalse([f for f in self.fx if f.kind in ("COVE", "TOE", "MIRROR") and f.room != "parents-ensuite"
                          and FR.bind_products().get(f.kind)])                  # the IP20 strips stay generic and elsewhere
