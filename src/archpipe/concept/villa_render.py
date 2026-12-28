"""D1 render scene (Phase 3/4): the design as a `villa-render/1` scene for the renderer (docs/villa-render-scene.md).

Everything the image shows comes from here, and every piece says what it is:
  - the SHELL is the daylight study's validated scene (`villa_daylight.scene`: walls with every opening placed = spec,
    slabs, columns, stair, ramp, deck and the whole context), re-materialised per room;
  - FINISHES per room (`FINISH`), chosen from the client's taste profile (knowledge/projects/villa-01/taste.json:
    warm contemporary, large-format stone, walnut, oak, boucle, brass, LED coves) — the questionnaire had no finishes
    answers, so they are ASSUMED and listed in every caption; walls and ceilings keep reflectance 0.80 / 0.85, the
    daylight study's assumption, except where stated (bathroom stone, cinema fabric, feature panels);
  - FALSE CEILINGS at 2.70 m and the coves (villa_lighting), FEATURE PANELS (walnut fluted TV wall, oak slatted
    headboard wall) and the GUARD round the stair opening (required, not yet in the Revit model) are DETAILS added
    here and labelled as such;
  - FURNITURE is villa_furnish3d (the checked layout); the assumed garden and
    outdoor teak lounge come from villa_landscape within the modeled yard;
  - LIGHTS are villa_lighting (verified iGuzzini products where bound, generic photometry otherwise, named);
  - DRESSING (plants, books, vases, art) is listed as dressing, not design.
Units metres, model axes, z absolute (GF FFL 0, basement FFL -3.0).
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .. import daylight as D
from .. import villa_env as E
from . import revit_spec as RS
from . import villa_daylight as VD
from . import villa_furnish as F
from . import villa_furnish3d as F3
from . import villa_lighting as VL
from . import villa_r11 as R
from .villa_landscape import TROUGH_COLOUR
from .authored_values import fill_defaults, override
from .physical_part import PartMeshList
from .component_kinds import component_kind
from .part_exemptions import annotate as annotate_part
from .mounting import MountItem, binding, check_mesh, Host, Finish, stacked_finish_bridge
from . import stair_mounting as SM
from ..model import stair_steel as STEEL
from . import garden_g4e
from ..blender import element_ids as EID
from ..interior import chosen as CH
from ..furniture import JOINERY_BED
from dataclasses import asdict

LZ = {"B": -3.0, "GF": 0.0}
ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "out" / "villa" / "render-d1"

# ------------------------------------------------------------------ materials (linear rgb; reflectance = target mean)
# RF defect 1 (L9P draft, 13 views): the scanned slabs/veneers were mapped at the scan's own width (marble 1.2 m,
# door oak 1.83 m), so rust-coloured vein blotches of 10-20 cm and 45 cm oak cathedrals read as over-scaled. ASSUMED
# policy, not a published figure: a stone or veneer figure is mapped at <= TEXTURE_FIGURE_MAX_M per image, so the
# principal figure is a few centimetres to ~15 cm; guard `tests/test_villa_render_texture_scale.py`.
TEXTURE_FIGURE_MAX_M = {"stone": 0.8, "veneer": 0.8}
M = {
    **garden_g4e.materials(),
    "plaster-warm-white": dict(kind="principled", base_rgb=[0.80, 0.785, 0.755], reflectance=0.80,
                               roughness=0.85, note="warm white matt emulsion on smooth gypsum plaster (0.80); "
                                                    "the first version used a rough plaster photo-texture: painted "
                                                    "walls are smooth"),
    "ceiling-white": dict(kind="principled", base_rgb=[0.86, 0.85, 0.83], reflectance=0.85, roughness=0.95,
                          note="gypsum false ceiling, matt white (0.85)"),
    "travertine": dict(kind="principled", asset="Marble014", base_rgb=[0.66, 0.63, 0.57], reflectance=0.55,
                       roughness=0.35, tile_m=0.6, contrast=0.8, note="honed cream stone, large format (ASSUMED; the first "
                                                          "texture read pink)"),
    "oak-floor": dict(kind="principled", asset="oak_wood_planks", base_rgb=[0.45, 0.33, 0.22], reflectance=0.33,
                      roughness=0.5, tile_m=1.20, grain_axis="x",
                      note="light oak engineered planks (ASSUMED); Poly Haven oak_wood_planks, real scan 1.20 m"),
    "marble-ensuite": dict(kind="principled", asset="Marble020", base_rgb=[0.66, 0.60, 0.52], reflectance=0.58,
                           roughness=0.25, tile_m=0.6, contrast=0.8, note="warm cream marble, large format (ASSUMED)"),
    "marble-bath": dict(kind="principled", asset="Marble014", base_rgb=[0.70, 0.66, 0.58], reflectance=0.62,
                        roughness=0.3, tile_m=0.6, contrast=0.8, note="cream marble, large format (ASSUMED)"),
    "marble-wet": dict(kind="principled", asset="Marble014", base_rgb=[0.62, 0.59, 0.53], reflectance=0.55,
                       roughness=0.45, tile_m=0.3,
                       note="ASSUMED smaller-format wet-zone stone look-alike; slip rating and product pending"),
    "marble-white": dict(kind="principled", asset="Marble012", base_rgb=[0.78, 0.78, 0.76], reflectance=0.72,
                         roughness=0.18, tile_m=0.7, note="white veined stone worktops (ASSUMED)"),
    # Client (2026-09-28): "for all the wood in the villa use a more natural texture it looks annoyingly fake". The
    # ambientCG Wood0xx sets above were a repeating printed-looking stripe; replaced with Poly Haven scanned veneers
    # (CC0, ops/workstation/library-manifest.json). tile_m is each asset's own real-world scan size
    # (api.polyhaven.com/info/<id> "dimensions", already in metres/mm as published) so the grain repeats at the size
    # it was actually cut, not an assumed one. The old `contrast` field pulled the photo toward its own mean colour
    # to hide the previous texture's printed striping; these are real scans (not tileable-repeat placeholders), so
    # it is REMOVED here (full photographed contrast kept) -- I could not preview the rendered result on this
    # machine, so this is a judgement call, not a measured one; check the next render for busy/repeating grain
    # before a client review.
    "walnut": dict(kind="principled", asset="natural_walnut_veneer", base_rgb=[0.20, 0.11, 0.06], reflectance=0.12,
                   roughness=0.45, tile_m=0.60, grain_axis="z",
                   note="walnut veneer joinery (ASSUMED); Poly Haven natural_walnut_veneer, real scan 1.00 m"),
    "oak": dict(kind="principled", asset="white_oak_veneer", base_rgb=[0.52, 0.40, 0.27], reflectance=0.40,
                roughness=0.5, tile_m=0.50, grain_axis="z",
                note="light oak veneer (ASSUMED); Poly Haven white_oak_veneer (paler than door-oak, per its own "
                     "'light oak' note), real scan 0.50 m"),
    "greige-lacquer": dict(kind="principled", base_rgb=[0.46, 0.42, 0.37], reflectance=0.43, roughness=0.35,
                           note="matt greige lacquer kitchen fronts (ASSUMED)"),
    "boucle": dict(kind="principled", asset="Fabric082A", base_rgb=[0.74, 0.70, 0.64], reflectance=0.66,
                   roughness=0.95, tile_m=0.3, note="cream boucle upholstery (ASSUMED)"),
    "linen": dict(kind="principled", asset="Fabric036", base_rgb=[0.55, 0.50, 0.43], reflectance=0.48,
                  roughness=0.95, tile_m=0.3, note="oatmeal linen upholstery (ASSUMED)"),
    "sage-fabric": dict(kind="principled", asset="Fabric066", base_rgb=[0.40, 0.44, 0.36], reflectance=0.38,
                        roughness=0.95, tile_m=0.3, note="sage cotton (kids, ASSUMED)"),
    "charcoal-fabric": dict(kind="principled", asset="Fabric030", base_rgb=[0.07, 0.07, 0.07], reflectance=0.07,
                            roughness=0.95, tile_m=0.4, note="charcoal acoustic fabric (cinema walls and loveseat; "
                                                             "0.07, not the 0.80 wall assumption: a media room)"),
    "taupe-fabric": dict(kind="principled", asset="Fabric036", base_rgb=[0.33, 0.28, 0.23], reflectance=0.25,
                         roughness=0.95, tile_m=0.4, note="warm taupe acoustic fabric panels (cinema walls, 0.25; the "
                                                           "first choice, charcoal 0.07, left the room unreadable)"),
    "bedding-white": dict(kind="principled", asset="Fabric081C", base_rgb=[0.82, 0.81, 0.78], reflectance=0.78,
                          roughness=0.95, tile_m=0.18, note="white cotton bedding (dressing of the bed, ASSUMED weave scale)"),
    "throw-taupe": dict(kind="principled", asset="Fabric036", base_rgb=[0.34, 0.29, 0.25], reflectance=0.28,
                         roughness=0.92, tile_m=0.22, note="ASSUMED woven taupe bed throw, dressing"),
    "rug": dict(kind="principled", asset="Carpet016", base_rgb=[0.62, 0.58, 0.51], reflectance=0.55, roughness=1.0,
                tile_m=0.8, note="wool rug (ASSUMED)"),
    "leather-brown": dict(kind="principled", asset="Leather030", base_rgb=[0.14, 0.08, 0.05], reflectance=0.10,
                          roughness=0.5, tile_m=0.5, note="cognac leather (ASSUMED)"),
    # Round-3 defect 5 (v31/v32 dressing): a small per-partner garment palette, replacing the single
    # colour-agnostic `fabrics` list every hanging garment drew from before.
    "garment-ivory": dict(kind="principled", base_rgb=[0.86, 0.83, 0.76], reflectance=0.55, roughness=0.6,
                          note="ASSUMED hanging garment fabric, ivory"),
    "garment-blush": dict(kind="principled", base_rgb=[0.70, 0.52, 0.50], reflectance=0.45, roughness=0.65,
                          note="ASSUMED hanging garment fabric, dusty blush"),
    "garment-terracotta": dict(kind="principled", base_rgb=[0.58, 0.32, 0.22], reflectance=0.35, roughness=0.7,
                               note="ASSUMED hanging garment fabric, terracotta"),
    "garment-sage-soft": dict(kind="principled", base_rgb=[0.46, 0.50, 0.40], reflectance=0.38, roughness=0.68,
                              note="ASSUMED hanging garment fabric, soft sage"),
    "garment-navy": dict(kind="principled", base_rgb=[0.10, 0.13, 0.22], reflectance=0.25, roughness=0.55,
                         note="ASSUMED hanging garment fabric, navy"),
    "garment-charcoal": dict(kind="principled", base_rgb=[0.16, 0.16, 0.17], reflectance=0.22, roughness=0.55,
                             note="ASSUMED hanging garment fabric, charcoal wool-blend weave"),
    "garment-stone": dict(kind="principled", base_rgb=[0.55, 0.52, 0.46], reflectance=0.42, roughness=0.6,
                          note="ASSUMED hanging garment fabric, stone grey"),
    "garment-olive": dict(kind="principled", base_rgb=[0.28, 0.30, 0.18], reflectance=0.28, roughness=0.62,
                          note="ASSUMED hanging garment fabric, olive"),
    "brass": dict(kind="principled", base_rgb=[0.80, 0.62, 0.34], reflectance=0.62, roughness=0.3, metallic=1.0,
                  note="brushed brass (flat, no texture held)"),
    "black-metal": dict(kind="principled", base_rgb=[0.03, 0.03, 0.03], reflectance=0.03, roughness=0.4,
                        metallic=1.0, note="black powder-coat metal"),
    "ceramic-white": dict(kind="principled", base_rgb=[0.85, 0.85, 0.84], reflectance=0.84, roughness=0.08,
                          note="glazed sanitary ceramic"),
    "screen-black": dict(kind="principled", base_rgb=[0.01, 0.01, 0.01], reflectance=0.01, roughness=0.05,
                         note="TV screen (off)"),
    "glass-clear": dict(kind="glass", base_rgb=[1, 1, 1], transmittance=0.70, interfaces=2, roughness=0.0,
                        note="clear double glazing, Tv 0.70 (Metric Handbook p. 9-8, the daylight study's value)"),
    "glass-guard": dict(kind="glass", base_rgb=[1, 1, 1], transmittance=0.85, interfaces=2, roughness=0.0,
                        note="laminated glass guard"),
    "glass-edge": dict(kind="principled", base_rgb=[0.58, 0.69, 0.65], reflectance=0.55,
                       roughness=0.12, note="ASSUMED polished laminated-glass exposed edge"),
    "opal-strip": dict(kind="principled", base_rgb=[0.88, 0.85, 0.78], reflectance=0.78,
                       roughness=0.32, note="ASSUMED opal diffuser over the designed cabinet LED strip"),
    "silvered-mirror": dict(kind="principled", base_rgb=[0.91, 0.92, 0.92], reflectance=0.92,
                            roughness=0.035, metallic=1.0, note="ASSUMED silvered glass vanity mirror"),
    "door-oak": dict(kind="principled", asset="oak_veneer_01", base_rgb=[0.52, 0.40, 0.27], reflectance=0.40,
                     roughness=0.5, tile_m=0.60, grain_axis="z",
                     note="flush oak veneer door, closed (ASSUMED); Poly Haven oak_veneer_01 (medium oak, not the "
                          "paler 'oak' joinery), real scan 1.83 m"),
    "render-exterior": dict(kind="principled", base_rgb=[0.50, 0.50, 0.50], reflectance=0.50,
                            roughness=0.85, note="neutral smooth mineral render on neighbouring buildings and apartment (ASSUMED; reflectance lowered 0.65 -> 0.50 by lane GI 2026-11-22, see paint-exterior-grey-green)"),
    "paint-exterior-grey-green": dict(kind="principled", base_rgb=[0.455, 0.518, 0.470], reflectance=0.50,
                                       roughness=0.85, note="ASSUMED matte mineral exterior render, very light grey with a green cast (G/R 1.14), stated reflectance 0.50; our exterior and boundary walls. "
                                       "Lane GI 2026-11-22: the earlier 0.65 blew to white in direct sun at the exterior-day exposure (house facade, garden views). No client exterior finish is held in the spec or "
                                       "the model; 0.50 is a mid-light render inside the lead's 0.75 bound. NO published exterior-render reflectance could be retrieved on this machine (the book index returned no hits), so the "
                                       "figure is an ASSUMPTION for the client to confirm, not a cited value"),
    "paving": dict(kind="principled", asset="PavingStones146", base_rgb=[0.62, 0.58, 0.52], reflectance=0.45,
                   roughness=0.8, tile_m=2.0, note="light stone paving (garden terrace, ASSUMED)"),
    "garden-gravel": dict(kind="principled", asset="gravel_ground_01", base_rgb=[0.47, 0.43, 0.36],
                          reflectance=0.32, roughness=1.0, tile_m=2.0, note="ASSUMED gravel beds, CC0 scan"),
    # Client round-3 (draft renders): "flat untextured mint-green plane" -- this dict had no `asset`, so
    # add_material's texture branch (villa_scene.py add_material, `if asset and kind in (...)`) never ran and the
    # court rendered as one flat Principled BSDF colour. Fix: a real CC0 grass PBR set (ambientCG Grass002, the
    # manifest's own short-cut-lawn scan, distinct from the Grass004 set already used for the garden lawn) mapped
    # at a 1.0 m tile and a less saturated green than the
    # earlier flat colour (G/R was 1.67; short artificial turf reads closer to G/R ~1.35 under daylight).
    "artificial-grass": dict(kind="principled", asset="Grass002", base_rgb=[0.16, 0.235, 0.105], reflectance=0.20,
                             roughness=0.92, tile_m=1.0,
                             note="ASSUMED drained artificial grass, short turf (ambientCG Grass002 CC0 scan, "
                                  "mapped tile 1.0 m); client 2026-09-29"),
    "strelitzia-foliage": dict(kind="principled",base_rgb=[.08,.20,.16],reflectance=.18,roughness=.58,
                                note="ASSUMED authored leathery blue-green Strelitzia foliage"),
    "stone-substrate": dict(kind="principled",base_rgb=[.48,.46,.42],reflectance=.45,roughness=.9,
                            note="ASSUMED unpolished mineral stone body, including buried underside; no floor texture"),
    "stepping-stone": dict(kind="principled", base_rgb=[0.62, 0.58, 0.50], reflectance=0.45,
                           roughness=0.85, note="ASSUMED flush honed sandstone stepping stones"),
    "trellis": dict(kind="principled", base_rgb=[0.16, 0.12, 0.08], reflectance=0.13,
                    roughness=0.7, note="ASSUMED timber wall trellis"),
    "bougainvillea-bract": dict(kind="principled", base_rgb=[0.58, 0.035, 0.25], reflectance=0.20,
                                roughness=0.85, note="ASSUMED procedural Bougainvillea glabra magenta bract mass"),
    "bougainvillea-leaf": dict(kind="principled", base_rgb=[0.07, 0.22, 0.055], reflectance=0.17,
                               roughness=0.78, note="ASSUMED procedural Bougainvillea glabra foliage"),
    "terracotta-red-glaze": dict(kind="principled",base_rgb=[0.42,0.075,0.035],reflectance=0.17,
                                 roughness=0.22,note="ASSUMED terracotta-red glazed ceramic; client decision 2026-10-05"),
    "top-trough-coating": dict(kind="principled",base_rgb=TROUGH_COLOUR["base_rgb"],reflectance=.08,
                              roughness=.48,metallic=0.0,
                              note=TROUGH_COLOUR["name"]+"; ASSUMED authored powder coating, not a manufacturer finish; weathering/loaded weight UNVERIFIED"),
    "top-rosemary-foliage": dict(kind="principled",base_rgb=[.065,.14,.075],reflectance=.10,roughness=.8,
                                note="ASSUMED authored prostrate rosemary needles"),
    "top-aloe-foliage": dict(kind="principled",base_rgb=[.15,.25,.17],reflectance=.20,roughness=.6,
                            note="ASSUMED authored Aloe vera rosette"),
    "garden-soil": dict(kind="principled",base_rgb=[0.065,0.038,0.018],reflectance=0.04,
                        roughness=1.0,note="ASSUMED visible potting soil"),
    "garden-foliage": dict(kind="principled",base_rgb=[0.035,0.15,0.045],reflectance=0.10,
                           roughness=0.72,note="ASSUMED young Aspidistra/Strelitzia blade appearance"),
    "g6-petrea-leaf": dict(kind="principled",base_rgb=[.025,.11,.035],reflectance=.085,roughness=.88,note="ASSUMED rough Petrea lamina"),
    "g6-jasmine-leaf": dict(kind="principled",base_rgb=[.022,.09,.029],reflectance=.07,roughness=.30,note="ASSUMED glossy small jasmine leaf"),
    "g6-pittosporum-leaf": dict(kind="principled",base_rgb=[.025,.10,.028],reflectance=.08,roughness=.34,note="ASSUMED glossy obovate Pittosporum"),
    "g6-loquat-leaf": dict(kind="principled",base_rgb=[.022,.075,.025],reflectance=.06,roughness=.42,note="ASSUMED leathery dark-green loquat"),
    "g6-shrub-wood": dict(kind="principled",base_rgb=[.055,.035,.014],reflectance=.035,roughness=.95,note="ASSUMED shaded shrub twigs"),
    "g6-leaf-vein": dict(kind="principled",base_rgb=[.085,.15,.05],reflectance=.12,roughness=.6,note="ASSUMED raised pinnate loquat veins"),
    "g6-wire-tie": dict(kind="principled",base_rgb=[.12,.14,.10],reflectance=.12,roughness=.85,note="ASSUMED training tie, capacity UNVERIFIED"),
    "g6-outdoor-timber": dict(kind="principled",base_rgb=[.30,.17,.075],reflectance=.21,roughness=.55,note="ASSUMED teak-tone original procedural outdoor lounge stand-in"),
    "g6-lavender-flower": dict(kind="principled",base_rgb=[.34,.13,.52],reflectance=.23,
                               roughness=.8,note="ASSUMED Petrea/Mona lavender flower appearance; no measured optical claim"),
    "g6-white-flower": dict(kind="principled",base_rgb=[.80,.78,.70],reflectance=.78,
                            roughness=.8,note="ASSUMED creamy star jasmine flower appearance"),
    "g6-bowl-glaze": dict(kind="principled",base_rgb=[.23,.28,.23],reflectance=.24,
                          roughness=.25,note="ASSUMED grey-green glazed ceramic bowl; client single-bowl exception; supplier UNVERIFIED"),
    "g6-outdoor-cushion": dict(kind="principled",base_rgb=[.62,.58,.50],reflectance=.55,
                               roughness=.95,note="ASSUMED sand outdoor cushion appearance; weather performance and product UNVERIFIED"),
    "shade-variegation": dict(kind="principled",base_rgb=[.55,.64,.39],reflectance=.5,roughness=.75,
                              note="ASSUMED cream variegation on spider-plant leaves"),
    "grape-ivy-leaf": dict(kind="principled",base_rgb=[.045,.16,.055],reflectance=.11,roughness=.68,
                           note="ASSUMED young Cissus alata trifoliate foliage; no bloom claim"),
    "star-jasmine-flower": dict(kind="principled",base_rgb=[0.80,0.78,0.70],reflectance=0.78,
                               roughness=0.80,note="ASSUMED young star jasmine white flowers"),
    "star-jasmine-leaf": dict(kind="principled",base_rgb=[0.035,0.15,0.045],reflectance=0.10,
                             roughness=0.65,note="ASSUMED young star jasmine foliage"),
    "garden-pebbles": dict(kind="principled", asset="floor_pebbles_01", base_rgb=[0.48, 0.46, 0.41],
                           reflectance=0.36, roughness=0.9, tile_m=1.5, note="ASSUMED pebble path joints, CC0 scan"),
    "garden-sandstone": dict(kind="principled", asset="sandstone_cracks", base_rgb=[0.60, 0.52, 0.40],
                             reflectance=0.42, roughness=0.85, tile_m=1.0, note="ASSUMED raised sandstone planters"),
    "lawn": dict(kind="principled", asset="Grass004", base_rgb=[0.10, 0.16, 0.05], reflectance=0.12,
                 roughness=1.0, tile_m=2.0, note="lawn (ASSUMED)"),
    "outdoor-fabric": dict(kind="principled", asset="Fabric036", base_rgb=[0.62, 0.58, 0.50], reflectance=0.55,
                           roughness=0.95, tile_m=0.3, note="ASSUMED outdoor acrylic fabric (garden lounge)"),
    "teak": dict(kind="principled", asset="teak_veneer", base_rgb=[0.35, 0.22, 0.12], reflectance=0.22, roughness=0.6,
                 tile_m=1.00, grain_axis="x", note="ASSUMED teak frame (garden lounge); Poly Haven teak_veneer, real scan 1.00 m"),
    "alu-bronze": dict(kind="principled", base_rgb=[0.10, 0.09, 0.08], reflectance=0.09, roughness=0.35,
                       metallic=1.0, note="dark bronze anodised aluminium window and door frames (ASSUMED)"),
    "stainless": dict(kind="principled", base_rgb=[0.62, 0.65, 0.66], reflectance=0.55, roughness=0.28,
                      metallic=1.0, note="ASSUMED brushed stainless drain grille; product pending"),
    "paint-white-satin": dict(kind="principled", base_rgb=[0.82, 0.81, 0.79], reflectance=0.80, roughness=0.35,
                              note="white satin paint (skirting, architraves)"),
    "white-paint-joinery": dict(kind="principled", base_rgb=[0.80, 0.79, 0.76], reflectance=0.78, roughness=0.4,
                                note="white painted joinery (bunk bed, shelving)"),
    # Curtains (client 2026-09-28): sheer + a heavy layer on a ceiling track in every bedroom/living-space window and
    # glazed garden door (see the `curtains` list below). "translucent" mixes the stated opaque colour with a
    # Translucent BSDF by `transmittance`; the ADR-0013 photo-texture pipeline in villa_scene.add_material was
    # extended to that kind so these keep a scanned weave like every other fabric here. tile_m is each asset's own
    # scanned physical size (api.polyhaven.com/info/<id> "dimensions"): a fine weave photographed close-up, so it
    # tiles many times across a curtain width -- unlike a wood veneer, a repeating weave is correct, not a defect.
    "curtain-sheer": dict(kind="translucent", asset="rough_linen", base_rgb=[0.86, 0.84, 0.79], reflectance=0.70,
                          transmittance=0.55, roughness=0.85, tile_m=0.27,
                          note="ASSUMED sheer linen curtain, transmittance 0.55 (daylight diffusion / daytime "
                               "privacy, open at the sides in every state); Poly Haven rough_linen, real scan 0.27 m"),
    # Notes avoid the words "dark"/"black" on purpose: render_qa.finish_matches_name treats either word in an
    # overridden material's note as a claim that the finish itself renders near-black (luminance <= 0.15, written
    # for "black-metal" / "dark bronze"). "Blackout" describes the lining's OPACITY (function), not its colour --
    # a taupe fabric matching the room -- and tripped that check as a false positive on the first render.
    "curtain-heavy": dict(kind="translucent", asset="crepe_satin", base_rgb=[0.40, 0.36, 0.31], reflectance=0.32,
                          transmittance=0.02, roughness=0.6, tile_m=0.266,
                          note="ASSUMED heavy curtain (bedrooms): opaque light-blocking lining, transmittance "
                               "0.02; Poly Haven crepe_satin, real scan 0.266 m"),
    "curtain-heavy-dimout": dict(kind="translucent", asset="crepe_satin", base_rgb=[0.40, 0.36, 0.31],
                                 reflectance=0.32, transmittance=0.10, roughness=0.6, tile_m=0.266,
                                 note="ASSUMED heavy curtain (living spaces): dim-out lining, transmittance 0.10 "
                                      "(fuller opacity reserved for bedrooms); Poly Haven crepe_satin, real scan "
                                      "0.266 m"),
}
M["oak-grain-x"] = dict(M["oak"], grain_axis="x", note="ASSUMED light oak veneer, grain along horizontal bed frame")
from . import garden_g4d
M.update(garden_g4d.materials())
M["walnut-grain-x"] = dict(M["walnut"], grain_axis="x", note="ASSUMED walnut veneer, grain along horizontal tops and shelves")
# Client (2026-09-28): tread wood and the ensuite vanity front read as long smeared streaks, "annoyingly fake".
# Confirmed by archpipe.blender.grain.mapping_rotated_span (pure-Python, tests/test_render_standard.py): plain
# "walnut" (grain_axis="z") sends one of the tread top face's two sampled coordinates to the tread's own 60 mm
# thickness -- a single texel row, stretched across the whole 900 mm tread. grain_axis="y" does not (it is the
# rotation that instead sends the tread's 900 mm length to the image's own grain axis, so the wood now grains
# along the tread, at the veneer's real scan scale, not across it).
M["walnut-grain-y"] = dict(M["walnut"], grain_axis="y", note="ASSUMED walnut veneer, grain along the tread's "
                           "own 900 mm length (stair treads only; see mapping_rotated_span)")

# Client finish mix (2026-11-23): every drawn finish is a REAL product's look-alike (knowledge/products/finishes/chosen.json,
# generated by scripts/build_chosen.py), mapped at the product's true format. These overwrite the assumed stand-ins above by
# scene material name, so the texture scale is the product's, not RF's assumed 0.6 m. Guard: tests/interior/test_chosen.py.
CHOSEN = CH.load()
for _name, _spec in CH.materials(CHOSEN).items():
    M[_name] = dict(_spec)

# room -> (floor, wall, ceiling) finishes
PUBLIC_B = ("lounge", "lounge-nook", "stair-b", "hall-b", "entry-b", "family", "kitchen", "kitchen-island", "dining",
            "dining-side", "living", "bar-alcove", "dirty-kitchen", "pantry", "store-ramp")
FINISH = {r: ("travertine", "plaster-warm-white", "ceiling-white") for r in PUBLIC_B}
fill_defaults(FINISH, {
    "cinema": ("rug", "taupe-fabric", "ceiling-white"),
    "guest-wc": ("marble-bath", "marble-bath", "ceiling-white"),
    "family-bath": ("marble-bath", "marble-bath", "ceiling-white"),
    "parents-ensuite": ("marble-bath", "marble-bath", "ceiling-white"),     # Marble020 read pink
})
for r in ("landing-gf", "corridor", "gallery-end", "study-game", "kids-a", "kids-b", "parents-bed", "parents-entry",
          "suite-vestibule", "parents-dressing", "parents-dressing-ext"):
    fill_defaults(FINISH, {r: ("oak-floor", "plaster-warm-white", "ceiling-white")})
for _rid, (_fl, _wl) in CH.room_finish(CHOSEN).items():
    FINISH[_rid] = (_fl, _wl, FINISH[_rid][2])
UNDER_SOFFIT = ("cinema", "store-ramp", "guest-wc", "dirty-kitchen")   # ceiling = the ramp/deck soffit lining
# Curtains (client 2026-09-28): every window/glazed garden door in a room of one of these occupancies gets a
# curtain -- "bedrooms + living spaces". Kitchens ("kitchen"/"utility"), sanitary rooms ("wc"/"bathroom"/"ensuite")
# and circulation ("stair") are deliberately excluded even though some carry windows.
CURTAIN_OCC = ("bedroom", "living", "dining", "study")

# ------------------------------------------------------------------ WP4-A: real furniture models
# ops/workstation/library-manifest.json records each library prop's measured native world AABB
# (bounds_m, glTF Y-up: x/z are the footprint axes, y is height) -- see its own "_bounds_note". Native units vary
# per asset (some are plainly cm/mm rather than the metres the field name claims -- e.g. sf_minotti_sofa's ~296
# native x for a real ~3 m sofa); the fit below is a dimensionless ratio (footprint / native) so it never needs to
# know which. NEVER hardcode a native size: read it from the manifest so a re-export changes the fit, not silently
# goes stale.
_MANIFEST_PATH = ROOT / "ops" / "workstation" / "library-manifest.json"
from archpipe.furniture_orientation import model_yaw, check_model_orientation
FIT_ASPECT_TOL = 0.12   # WP4-A: aspect mismatch on the footprint axes beyond this keeps the procedural builder
FIT_HEIGHT_TOL = 0.05   # WP4-A GUARD: scaled height beyond +-5% of the piece's reference height likewise falls back


def _load_manifest_bounds():
    try:
        data = json.loads(_MANIFEST_PATH.read_text())
    except FileNotFoundError:
        return {}
    return {p["id"]: p["bounds_m"] for p in data.get("props", []) if p.get("bounds_m")}


MANIFEST_BOUNDS = _load_manifest_bounds()
MANIFEST_FRONTS = {p["id"]: p.get("front_axis") for p in json.loads(_MANIFEST_PATH.read_text())["props"]}


def native_size(bounds):
    """(width_x, height_y, depth_z) of one manifest bounds_m entry (glTF Y-up)."""
    lo, hi = bounds["min"], bounds["max"]
    return hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]


def fit_uniform_scale(footprint_w, footprint_d, footprint_h, bounds,
                       aspect_tol=FIT_ASPECT_TOL, height_tol=FIT_HEIGHT_TOL):
    """WP4-A fit rule: scale = min over the footprint axes of footprint/native, applied UNIFORMLY on every axis --
    never distort. Falls back (ok=False) when the two footprint axes disagree by more than `aspect_tol` on the
    scale they would need, or when the uniformly-scaled height misses `footprint_h` (the piece's reference height:
    its own `h`, or a generated builder's own overall height where `h` is a top/mattress reference instead -- see
    the WP4 report) by more than `height_tol`. One function drives both the fallback decision and the GUARD test
    that re-checks a placed model's world box, so nothing can pass fit and fail the guard."""
    if not bounds:
        return {"ok": False, "reason": "no manifest bounds for this asset"}
    nx, ny, nz = native_size(bounds)
    if min(nx, ny, nz) <= 0 or footprint_w <= 0 or footprint_d <= 0 or footprint_h <= 0:
        return {"ok": False, "reason": "degenerate native or footprint size"}
    sx, sz = footprint_w / nx, footprint_d / nz
    scale = min(sx, sz)
    aspect_mismatch = abs(sx - sz) / scale
    height = ny * scale
    height_err = abs(height - footprint_h) / footprint_h
    result = {"scale": scale, "native_size": (nx, ny, nz), "aspect_mismatch": aspect_mismatch,
              "scaled_height": height, "height_err": height_err}
    if aspect_mismatch > aspect_tol:
        result.update(ok=False, reason="footprint aspect mismatch %.1f%% exceeds %.0f%%" %
                       (aspect_mismatch * 100, aspect_tol * 100))
        return result
    if height_err > height_tol:
        result.update(ok=False, reason="scaled height %.3f m misses the %.3f m reference by %.1f%% (> %.0f%%)" %
                       (height, footprint_h, height_err * 100, height_tol * 100))
        return result
    result["ok"] = True
    return result


# ------------------------------------------------------------------ geometry helpers
def box_faces(x0, y0, z0, x1, y1, z1):
    """Six outward CCW quads of an axis-aligned box."""
    return [[[x0, y0, z0], [x0, y1, z0], [x1, y1, z0], [x1, y0, z0]],          # bottom (normal -z)
            [[x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]],          # top
            [[x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1]],          # -y
            [[x1, y1, z0], [x0, y1, z0], [x0, y1, z1], [x1, y1, z1]],          # +y
            [[x0, y1, z0], [x0, y0, z0], [x0, y0, z1], [x0, y1, z1]],          # -x
            [[x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [x1, y0, z1]]]          # +x


def pane_faces(front, back):
    """Close a thin pane into a watertight solid given two matching 4-point rings (`front`, `back`) in the SAME
    vertex order, offset along the pane's thin axis. `front` must already be wound CCW as seen from its own
    outward side (the usual mesh()-face convention) -- `back` is then closed by reversing it and bridging the
    four edges. Used for round-3 defect 4 (ensuite bath screen / stair glass): a refractive `kind="glass"`
    material rendered as a zero-thickness plane (`glass-bath-screen`, interfaces=1) reads as a mirror, because a
    ray entering the front face has nowhere to exit -- Cycles' glass BSDF needs a second, physically separated
    interface. Unlike `box_faces` (axis-aligned only), this also closes the sloped stair-glass panels, whose
    faces follow the tread nosing profile."""
    faces = [front, back[::-1]]
    for i in range(len(front)):
        j = (i + 1) % len(front)
        faces.append([front[j], front[i], back[i], back[j]])
    return faces


def rod_faces(p0, p1, w):
    """A closed square-section rod between two arbitrary 3D points (round-3 defect 6: the swing-arm lamp's
    knuckle-jointed segments are not axis-aligned, so `box_faces` cannot describe them). Builds an orthonormal
    frame around the segment direction (a world-up reference, degenerate only for a near-vertical rod, which no
    swing-arm segment here is) and closes the two end squares with `pane_faces`."""
    dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    length = math.sqrt(dx*dx + dy*dy + dz*dz) or 1e-9
    d = (dx / length, dy / length, dz / length)
    # A world-up reference degenerates (zero cross product) for a near-VERTICAL rod, such as a hanger's own
    # straight-down neck -- caught by test_render_contract's "degenerate polygon" check on the real scene, not
    # a synthetic case. Switch to a world-X reference whenever the rod is within ~8 degrees of vertical.
    up = (1.0, 0.0, 0.0) if abs(d[2]) > 0.99 else (0.0, 0.0, 1.0)
    rx, ry, rz = d[1]*up[2] - d[2]*up[1], d[2]*up[0] - d[0]*up[2], d[0]*up[1] - d[1]*up[0]
    rl = math.sqrt(rx*rx + ry*ry + rz*rz) or 1e-9
    r = (rx / rl, ry / rl, rz / rl)
    u = (r[1]*d[2] - r[2]*d[1], r[2]*d[0] - r[0]*d[2], r[0]*d[1] - r[1]*d[0])
    hw = w / 2

    def square(p, sign_r, sign_u):
        return [p[i] + sign_r*hw*r[i] + sign_u*hw*u[i] for i in range(3)]
    a = [square(p0, -1, -1), square(p0, 1, -1), square(p0, 1, 1), square(p0, -1, 1)]
    b = [square(p1, -1, -1), square(p1, 1, -1), square(p1, 1, 1), square(p1, -1, 1)]
    return pane_faces(a, b)


def round_tube(p0, p1, radius, n=16):
    """Closed circular section between two points, including both end caps."""
    d = [p1[i] - p0[i] for i in range(3)]
    length = math.sqrt(sum(v*v for v in d))
    if length <= 1e-6 or radius <= 0:
        raise ValueError("round tube needs positive length and radius")
    d = [v / length for v in d]
    ref = [1., 0., 0.] if abs(d[2]) > .9 else [0., 0., 1.]
    r = [d[1]*ref[2]-d[2]*ref[1], d[2]*ref[0]-d[0]*ref[2], d[0]*ref[1]-d[1]*ref[0]]
    rl = math.sqrt(sum(v*v for v in r))
    r = [v / rl for v in r]
    u = [r[1]*d[2]-r[2]*d[1], r[2]*d[0]-r[0]*d[2], r[0]*d[1]-r[1]*d[0]]
    def ring(p):
        return [[p[j] + radius*(math.cos(2*math.pi*k/n)*r[j] + math.sin(2*math.pi*k/n)*u[j])
                 for j in range(3)] for k in range(n)]
    return pane_faces(ring(p0), ring(p1))


def quad_up(x0, y0, x1, y1, z):
    return [[x0, y0, z], [x1, y0, z], [x1, y1, z], [x0, y1, z]]


def quad_down(x0, y0, x1, y1, z):
    return [[x0, y0, z], [x0, y1, z], [x1, y1, z], [x1, y0, z]]


def disc_down(cx, cy, z, r, n=16):
    # The visible underside is the lower face of a shallow closed disc.
    # Its clockwise ring faces down; pane_faces closes the rim and upper face.
    lower = [[cx + r * math.cos(-2 * math.pi * k / n),
              cy + r * math.sin(-2 * math.pi * k / n), z] for k in range(n)]
    upper = [[x, y, z + 0.002] for x, y, _ in lower]
    return pane_faces(lower, upper)


def sphere(cx, cy, cz, r, nu=16, nv=10):
    faces = []
    for j in range(nv):
        t0, t1 = math.pi * j / nv, math.pi * (j + 1) / nv
        for i in range(nu):
            p0, p1 = 2 * math.pi * i / nu, 2 * math.pi * (i + 1) / nu
            pts = []
            for t, p in ((t0, p0), (t1, p0), (t1, p1), (t0, p1)):
                pts.append([round(cx + r * math.sin(t) * math.cos(p), 5), round(cy + r * math.sin(t) * math.sin(p), 5),
                            round(cz + r * math.cos(t), 5)])
            uniq = [q for k, q in enumerate(pts) if q not in pts[:k]]
            if len(uniq) >= 3:
                faces.append(uniq)
    return faces


def _normal(pts):
    nx = ny = nz = 0.0
    for a, b in zip(pts, pts[1:] + pts[:1]):
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    L = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
    return nx / L, ny / L, nz / L


def _room_at(lay, x, y, z):
    lv = "B" if z < -0.05 else ("GF" if z < 2.85 else None)
    if lv is None:
        return None
    best = None
    for rid, r in lay["rooms"].items():
        if r["level"] != lv:
            continue
        x0, y0, x1, y1 = r["rect"]
        if x0 - 1e-6 <= x <= x1 + 1e-6 and y0 - 1e-6 <= y <= y1 + 1e-6:
            if best is None or r.get("part_of") is None:
                best = rid
    return best


def _environment_face_sources():
    """Recover source IDs from the same environment prisms used by the daylight scene.

    The daylight Face has only a material tag; its source ID must be recovered
    from the authored geometry, not inferred from a face's position.
    """
    sources = {}
    for element in E.spec()["elements"]:
        if element.get("kind") != "box":
            continue
        faces = D.prism_z(VD._m(element["pts"]), element["z0"] / 1000,
                          element["z1"] / 1000, "context", "context", "context")
        for face in faces:
            sources[tuple(face.points)] = element["id"]
    return sources


# ------------------------------------------------------------------ the scene
SHEER_HALF_STATE = "sheer-half"
DAY_CURTAIN_STATE_STATES = ("day",)        # views of these states declare the half-drawn sheer state (client 2026-11-22)


def sheer_half_inner(width, opening_kind):
    """Distance from the opening centre to the inner edge of each sheer leaf when half drawn (RF, client option b).

    Each leaf covers a quarter of the opening, so the pair covers half of it. A garden door keeps the F.BODY
    (0.914 m, card mitton-path-of-travel-min) clear gap that the open state already guarantees. The sheer is the
    design's modelled one, on the design's track; only its position along the track is the declared state."""
    from . import villa_furnish as F
    inner = width / 4
    if opening_kind == "garden-door":
        inner = max(inner, F.BODY / 2)
    return round(inner, 3)


def curtain_hidden_meshes(curtains, state):
    """Authored curtain visibility shared by still and moving cameras."""
    suffixes = ('-heavy-closed',) if state == 'day' else ('-heavy-open-l', '-heavy-open-r')
    out = []
    for c in curtains:
        if c.get('fixed_drapes'):
            # fixed side drapes always stand; the draw layer never exists; the roller is lowered at night only
            out += [c['id'] + '-heavy-closed'] + (['detail-roller-' + c['id'] + '-fabric'] if state == 'day' else [])
        else:
            out += [c['id'] + suffix for suffix in suffixes]
    return out


def sun_for_timestamp(when, location=None):
    """Authored local timestamp to the solar API's UTC boundary.

    UTC means Coordinated Universal Time. Naive timestamps refuse rather
    than silently taking the workstation's local timezone.
    """
    from datetime import datetime, timezone
    from ..solar import sun_position
    import yaml
    time = datetime.fromisoformat(when)
    if time.tzinfo is None:
        raise ValueError('Authored solar timestamp requires an explicit timezone')
    location = location or yaml.safe_load((ROOT/'spec/villa-site.yaml').read_text())['location']
    sun = sun_position(time.astimezone(timezone.utc), location['latitude'], location['longitude'])
    return {'altitude_deg':round(sun.altitude,2), 'azimuth_true_deg':round(sun.azimuth,2)}


def require_untracked_inputs():
    """Fail before the long build, with the fix, when the git-ignored luminaire library is absent.

    Without it the build ran ~9 min and died with a bare `sqlite3.OperationalError: unable to open database file`
    in fixture_record.bind_products. A worktree has no assets/: copy assets/user from the main checkout.
    """
    from ..luminaires.library import LIBRARY
    if not (LIBRARY / "library.sqlite").is_file():
        raise FileNotFoundError(
            "missing " + str(LIBRARY / "library.sqlite") + " (assets/user is git-ignored; copy it from the main "
            "checkout, e.g. cp -r <main>/assets/user " + str(ROOT / "assets") + "/). See docs/lanes/P-pipeline.md")


GARDEN_SOURCE = "ldb"      # lane GI: the decided garden (landscape/build) is the D1 garden; "legacy" = villa_landscape.build (the G-series garden, kept for its own tests)


def garden_ldb(mats, views, shell_meshes):
    """The decided garden in the production scene (lane GI): meshes, props, notes, plan of `landscape.build.production.garden()`; garden materials join `mats`; every garden
    view gets its season (leaf-off for a view dated Dec-Feb) and fire-pit state as hidden meshes, and its subjects re-pointed at the garden objects in frame."""
    from ..landscape.build import production as PRD
    g = PRD.garden()
    for name, spec in g["materials"].items():
        mats.setdefault(name, spec)
    for v in views:
        PRD.prepare_view(v, g)
    PRD.reveal_ground(shell_meshes, g)       # the shell's own yard floor is cut back under the garden's surfaces and ponds
    return g["meshes"], g["props"], g["notes"], g["plan"]


def build(lay=None, views=None, *, collect_part_failures=False, bed_replacements=()):
    from .build_cache import scope
    from .sanitary_relocation import input_revision
    require_untracked_inputs()
    with scope(), input_revision(True):
        return _build(lay, views, collect_part_failures=collect_part_failures,bed_replacements=bed_replacements)


def _build(lay=None, views=None, *, collect_part_failures=False, bed_replacements=()):
    lay = lay or R.design("D1")
    sp = RS.build(lay)
    stair_host = SM.wall_host(sp)
    stair_finished_y = SM.finished_y(stair_host)
    return_host, return_end = SM.return_host(sp)
    stair_hosts = {h.id: h for h in (stair_host, return_host)}
    # Working construction interfaces are clipped by mounting/finish builders
    # below. Strict Part admission applies to their completed exported solids.
    meshes, notes = PartMeshList(collect=True), []
    diagnostic_meshes = []
    mats = dict(M)

    views = views if views is not None else VIEWS(lay)
    doorway_cams = {v["id"]: v["camera"]["position"][:3] for v in views if v["camera"].get("reframed") == "doorway"}
    SOFT = {"boucle", "linen", "sage-fabric", "taupe-fabric", "charcoal-fabric", "bedding-white", "outdoor-fabric"} | \
        {n for n in M if n.startswith(("fin-cushion", "fin-throw"))}

    PARENTS_HEAD_Y = F.clear_rect(lay, "parents-bed")[1]      # the bed's head wall (south wall of the room)
    declared_ids = {}     # mesh id -> element ids named at creation; kept out of the mesh dicts until attach(), because
    #                       furniture_stage2 hashes every mesh attribute and the ids must not change its receipt

    def mesh(mid, mat, faces, group, *, kind, room=None, label=None, **kw):
        if mat == "brass" and room == "parents-ensuite":
            mat = "brass-ensuite"        # client 2026-11-24: the ensuite's brass is the Gessi316 finish 727 (chosen.json), same geometry
        if "element_ids" in kw:
            declared_ids[mid] = {k: kw.pop(k) for k in ("element_ids", "faces_by_element") if k in kw}
        if group in ("furniture", "dressing") and "bevel_m" not in kw and mat not in ("glass-guard", "rug") \
                and not mat.startswith("fin-rug"):
            # real pieces have no knife edges: 4 mm on hard pieces, soft rounded edges on upholstery and bedding
            if mat in SOFT:
                kw.update(bevel_m=0.02, subdivide=1)
            else:
                kw.update(bevel_m=0.004)
        meshes.append(annotate_part(dict(id=mid, group=group, material=mat, room=room, label=label or mid,
                           faces=faces, part_kind=kind, **kw)))

    # ---- shell: the daylight scene's faces, re-materialised
    with EID.trace_adds() as shell_calls:
        shell = VD.scene(lay)
    shell_owner = EID.shell_owners(shell, shell_calls, sp, lay)
    id_registry = EID.Registry()          # tracked shell faces: element identity survives the finish merge below
    for face, owner_id in zip(shell.faces, shell_owner):
        id_registry.add([list(p) for p in face.points], owner_id)
    from ..model import spec_source as _SS
    door_model_ids = [e.id for e in _SS.doors(sp, _SS.walls(sp))]    # same order as sp["doors"]
    environment_sources = _environment_face_sources()
    stair_boxes = [[v / 1000.0 for v in b] for b in sp["stair"]]
    flight_boxes = [b for b in stair_boxes if b[5] - b[2] < 0.3]
    stair_x0, stair_x1 = min(b[0] for b in flight_boxes), max(b[3] for b in flight_boxes)
    buckets = {}
    for face_index, f in enumerate(shell.faces):
        pts = [list(p) for p in f.points]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        cz = sum(p[2] for p in pts) / len(pts)
        mat, room = None, None
        source = environment_sources.get(tuple(tuple(p) for p in f.points))
        boundary = source is not None and (source.startswith("fence-") or source == "yard-wall-ne")
        if any(all(b[0] - 1e-3 <= p[0] <= b[3] + 1e-3 and b[1] - 1e-3 <= p[1] <= b[4] + 1e-3 and
                   b[2] - 1e-3 <= p[2] <= b[5] + 1e-3 for p in pts) for b in stair_boxes):
            mat = "walnut-grain-y"                                # the floating treads: grain along the tread's length
        elif f.material == "glass":
            mat = "glass-clear"
        elif f.material == "door":
            n = _normal(pts)
            room = _room_at(lay, cx + 0.06 * n[0], cy + 0.06 * n[1], cz)
            mat = "door-oak"
            # a camera standing in this door's opening: the door is open for that view (its leaf is hidden there
            # and stated in the caption); every other view keeps it closed
            # the same storey only (a basement camera opened the ground-floor door above it)
            opened = [vid for vid, (px, py, pz) in doorway_cams.items()
                      if math.hypot(cx - px, cy - py) < 0.9 and abs(cz - (pz - 0.3)) < 1.5]
            if opened:
                room = "open-for:" + ",".join(opened)
        elif f.material in ("context", "white"):
            n = _normal(pts)
            inside = _room_at(lay, cx + 0.06 * n[0], cy + 0.06 * n[1], cz + 0.06 * n[2])
            # the kept beams and columns are context solids: inside a room they are plastered and painted
            mat = ("paint-exterior-grey-green" if boundary else
                   "plaster-warm-white" if inside in FINISH and source is not None and
                   source.startswith(("beam-0-", "column-")) else
                   "paint-exterior-grey-green" if source is not None and source.startswith(("beam-0-", "column-")) else
                   "paving" if source == "entrance-steps" else "render-exterior")
            room = inside if inside in FINISH else None
        elif f.material == "ground":
            mat = "paving"
        elif f.material in ("floor", "ceiling"):
            # by the face's real normal: the daylight scene's ramp prism carries its tags inverted (harmless in
            # Radiance, whose materials are two-sided; the cinema soffit rendered as floor stone)
            n = _normal(pts)
            if n[2] < -0.5:
                mat = "ceiling-white"
            elif n[2] > 0.5:
                above = _room_at(lay, cx, cy, cz + 0.1)
                mat = "travertine" if above in FINISH else "paving"
            else:
                mat = "paint-exterior-grey-green"   # exposed slab / ramp edge, ASSUMED painted finish
        elif _normal(pts)[2] < -0.5:                            # a downward face (the sloped ramp soffit over the
            mat = "ceiling-white"                               # cinema was dressed as wall fabric): a ceiling
        else:                                                    # "wall": our walls, columns, infills, rails
            n = _normal(pts)
            room = _room_at(lay, cx + 0.06 * n[0], cy + 0.06 * n[1], cz)
            mat = FINISH[room][1] if room in FINISH else "paint-exterior-grey-green"
            # client (2026-11-23): Nile Clay as a feature wall behind the bed ONLY: the parents' bedroom's head wall (the
            # +y-facing face on the room's clear y0), floor to slab, openings left as the shell has them. Set on the shell
            # face so the physical plaster finish layers (finish_layers.py) inherit it; a loose overlay sat inside them.
            if room == "parents-bed" and n[1] > 0.9 and abs(cy - PARENTS_HEAD_Y) < 0.1:
                mat = "fin-wall-feature"
        # Ground finishes are only eligible on upward/side surfaces. Apply
        # this after semantic classification so context steps cannot bypass it.
        from .garden_render_review import GROUND_ONLY
        if mat in GROUND_ONLY and _normal(pts)[2] < -.7:
            mat = "ceiling-white"
        # Apply the authored plaster layer to the occupied party-wall face.
        # Structural shell and treads retain their common CAD datum. Keep this
        # small package separate in the export so its finish is measurable.
        if (mat == "plaster-warm-white" and _normal(pts)[1] > 0.5 and
                all(abs(p[1] - return_host.structural_point[1]) < 1e-8 for p in pts) and
                max(p[0] for p in pts) > stair_x0 and min(p[0] for p in pts) < stair_x1):
            unchanged, finished = SM.plaster_faces(pts, return_host, stair_x0, stair_x1)
            for derived in list(unchanged) + ([finished] if finished else []):
                id_registry.add(derived, shell_owner[face_index])
            if unchanged:
                buckets.setdefault((mat, room, source), []).extend(unchanged)
            if finished:
                buckets.setdefault((mat, room, return_host.id), []).append(finished)
            continue
        if (mat == "plaster-warm-white" and _normal(pts)[1] > 0.5 and
                all(abs(p[1] - stair_host.structural_point[1]) < 1e-8 for p in pts) and
                max(p[0] for p in pts) > stair_x0 and min(p[0] for p in pts) < stair_x1):
            unchanged, finished = SM.plaster_faces(pts, stair_host, stair_x0, stair_x1)
            for derived in list(unchanged) + ([finished] if finished else []):
                id_registry.add(derived, shell_owner[face_index])
            if unchanged:
                buckets.setdefault((mat, room, source), []).extend(unchanged)
            if finished:
                buckets.setdefault((mat, room, stair_host.id), []).append(finished)
            continue
        key = (mat, room if mat not in ("render-exterior", "paint-exterior-grey-green", "paving", "travertine", "ceiling-white", "glass-clear")
               else None, source)
        if mat == "glass-clear":
            # The shell supplies a single quad. A refractive shader requires two physical
            # interfaces; retain the stated total transmission across the closed 10 mm pane.
            if len(pts) != 4:
                raise ValueError("architectural glass pane must have four corners")
            n = _normal(pts)
            glazed_slider = next((d for d in sp["doors"] if d.get("glazed") and d.get("sliding") and
                                  abs(cx - d["x"]) < .01 and abs(cy - d["y"]) < .15 and
                                  abs(max(p[0] for p in pts) - min(p[0] for p in pts) - d["width"]) < .01), None)
            panes = [pts]
            if glazed_slider:
                xa, xb = min(p[0] for p in pts), max(p[0] for p in pts)
                za, zb = min(p[2] for p in pts), max(p[2] for p in pts)
                mid = (xa + xb) / 2
                panes = [[[a, cy, za], [b, cy, za], [b, cy, zb], [a, cy, zb]]
                         for a, b in ((xa, mid), (mid, xb))]
            for leaf_index, front in enumerate(panes):
                back = [[p[i] - 0.01 * n[i] for i in range(3)] for p in front]
                leaf_key = (mat, room, "glazed-slider-%.3f-%.3f-leaf-%d" %
                            (glazed_slider["x"], glazed_slider["y"], leaf_index)) if glazed_slider else key
                made = pane_faces(front, back)
                for derived in made:
                    id_registry.add(derived, shell_owner[face_index])
                buckets.setdefault(leaf_key, []).extend(made)
        else:
            buckets.setdefault(key, []).append(pts)
    hide = {}
    for k, ((mat, room, source), faces) in enumerate(sorted(buckets.items(), key=lambda kv: (kv[0][0] == "fin-wall-feature", kv[0][0], kv[0][1] or "", kv[0][2] or ""))):
        # (the parents' feature-wall bucket sorts LAST: shell bucket ids are frozen in fixtures, and a new material name in
        # the middle of the alphabetical order would renumber every later bucket)
        grp = "context" if mat == "render-exterior" else "shell"
        if room and room.startswith("open-for:"):
            mid = "door-open-%03d" % k
            mesh(mid, mat, faces, grp, label="door leaf, open in " + room[9:], keep_object=True, kind="door-leaf")
            for vid in room[9:].split(","):
                hide.setdefault(vid, []).append(mid)
            continue
        mesh("shell-%03d-%s" % (k, mat), mat, faces, grp, room=room, label=room or mat,
             source_id=source or "villa-shell", kind="glass-pane" if mat == "glass-clear" else "door-leaf" if mat == "door-oak" else "finish-layer")
        if source in stair_hosts:
            meshes[-1]["finished_host_id"] = source
    party_faces = [f for m in meshes if m.get("finished_host_id") == stair_host.id for f in m["faces"]]
    lower = [f for f in party_faces if max(p[2] for p in f) < 0]
    upper = [f for f in party_faces if min(p[2] for p in f) >= 0]
    bridge = stacked_finish_bridge(stair_host, stair_host, lower, upper, VD.SLAB_T)
    mesh("finish-stair-stacked-slab-edge", "plaster-warm-white", bridge, "shell", room="stair-b",
         label="Continuous coplanar stacked-wall plaster across slab edge", kind="finish-layer",
         finished_host_id=stair_host.id,
         # the strip is continuous plaster across the slab edge: it belongs to both walls (every face to each)
         element_ids=sorted({e for e in (id_registry.lookup(f) for f in party_faces) if e}))
    notes.append("ASSUMED exterior finish: our walls, ground-floor perimeter beams, exposed slab/ramp edges and boundary/fence walls use smooth very light grey-green mineral paint, reflectance 0.65. Entrance steps are paved; soffits are painted white. Neighbour and apartment context remains neutral mineral render; all exposed construction faces receive a stated finish.")
    for v in views:
        if v["id"] in hide:
            if "hide_meshes" in v:
                override(v, "hide_meshes", v["hide_meshes"] + hide[v["id"]],
                         "hide the open doorway leaf while retaining declared hidden meshes")
            else:
                fill_defaults(v, {"hide_meshes": hide[v["id"]]})
            fill_defaults(v, {"caption_notes": []})
            override(v, "caption_notes", v["caption_notes"] +
                     ["Taken from the doorway with the door open (its leaf not shown)."],
                     "explain the hidden open doorway leaf in the view caption")

    # ---- per-room floor finishes (2 mm over the slab) and false ceilings / coves
    cove_rooms = {f.extra.get("cove_room") for f in VL.design(lay) if f.kind == "COVE" and f.extra.get("cove_room")}
    one_side = {f.extra["cove_band"]["room"]: f.extra["cove_band"] for f in VL.design(lay) if f.kind == "COVE" and f.extra.get("cove_band")}
    for rid, r in lay["rooms"].items():
        if rid not in FINISH:
            continue
        x0, y0, x1, y1 = F.clear_rect(lay, rid)
        z = LZ[r["level"]]
        if rid not in ("stair-b",):
            mesh("floor-" + rid, FINISH[rid][0], [quad_up(x0, y0, x1, y1, z + 0.002)], "shell", room=rid,
                 label=rid, kind="finish-layer", surface=True, occupied_side=(0,0,1))
        if rid in UNDER_SOFFIT or rid in ("stair-b",):
            continue
        zc = z + VL.ROOM_CEILING.get(rid, VL.CEILING)
        if rid in one_side:
            # L6d (LV open item): ONE cove side. A lowered band at 2.70 on the named side (the bedroom's ceiling carried into the lobby), a
            # 30 mm upstand on its room-side edge, the strip in the coffer above the band; the field is the 2.80 slab soffit. The strip is
            # below the soffit and above the band: the band hides it from below on the bedroom side, the upstand from the lobby.
            cb = one_side[rid]
            assert cb["side"] == "y1", "only the y1 (north) side is built"
            yb = y1 - cb["depth"]
            yw = yb + VL.LOBBY_COVE_SETBACK + VL.LOBBY_COVE_BACK        # trough back wall: the coffer is closed behind the strip
            mesh("ceiling-" + rid + "-trough", "ceiling-white", [[[x0, yw, zc], [x1, yw, zc], [x1, yw, z + VL.COVE_FIELD],
                 [x0, yw, z + VL.COVE_FIELD]]], "shell", room=rid, label="detail: cove trough back wall (closes the coffer behind the strip)",
                 kind="finish-layer", surface=True, occupied_side=(0, -1, 0))
            mesh("ceiling-" + rid, "ceiling-white", [quad_down(x0, yb, x1, y1, zc),
                 [[x1, yb, zc], [x0, yb, zc], [x0, yb, zc + VL.LOBBY_COVE_UPSTAND], [x1, yb, zc + VL.LOBBY_COVE_UPSTAND]]], "shell", room=rid,
                 label="detail: cove band (2.70) with 30 mm upstand, strip on the band in a closed trough under the 2.80 soffit", kind="finish-layer", surface=True,
                 occupied_side=(0, 0, -1))
        elif rid in cove_rooms:
            b = VL.COVE_BAND
            ring = [quad_down(x0, y0, x1, y0 + b, zc), quad_down(x0, y1 - b, x1, y1, zc),
                    quad_down(x0, y0 + b, x0 + b, y1 - b, zc), quad_down(x1 - b, y0 + b, x1, y1 - b, zc)]
            lip = []                                              # the fascia hiding the strip, 80 mm
            for (xa, ya, xb, yb) in ((x0 + b, y0 + b, x1 - b, y0 + b), (x1 - b, y1 - b, x0 + b, y1 - b),
                                     (x0 + b, y1 - b, x0 + b, y0 + b), (x1 - b, y0 + b, x1 - b, y1 - b)):
                lip.append([[xa, ya, zc], [xb, yb, zc], [xb, yb, zc + 0.08], [xa, ya, zc + 0.08]])
            mesh("ceiling-" + rid, "ceiling-white", ring + lip, "shell", room=rid,
                 label="detail: cove ceiling (band at 2.70, field 2.80)", kind="finish-layer", surface=True, occupied_side=(0,0,-1))
        else:
            if rid == "bar-alcove":                      # up to the party beam's face: no slot between ceiling and beam
                y1 = E.SOUTH_BEAMS_GF[0][1][1] / 1000
            mesh("ceiling-" + rid, "ceiling-white", [quad_down(x0, y0, x1, y1, zc)], "shell", room=rid,
                 label="detail: false ceiling %.2f" % (zc - z), kind="finish-layer", surface=True, occupied_side=(0,0,-1))
    notes.append("False ceilings at 2.70 m (plenum for the flush fittings; the daylight study assumed 2.80 m).")

    # ---- feature panels and the guard (details added here)
    it = {i["id"]: i for i in F.layout(lay)}
    L = F.clear_rect(lay, "lounge")
    tv = F.footprint(it["lounge-tv"])
    faces = []
    for k in range(int((tv[2] + 0.6 - (tv[0] - 0.6)) / 0.06)):
        xa = tv[0] - 0.6 + k * 0.06
        faces += box_faces(xa, L[3] - 0.04, LZ["B"], xa + 0.04, L[3], LZ["B"] + VL.CEILING)
    mesh("detail-tv-fluting", "walnut", faces, "furniture", room="lounge", label="detail: walnut fluted TV wall", kind="wall-panel",
         element_ids=["furn-lounge-tv"])
    PB = F.clear_rect(lay, "parents-bed")
    bed = F.footprint(it["pb-bed"])
    faces = []
    # Client FINAL 2026-11-26 (R3): the slat feature is on the CORRIDOR-SIDE (west, x = PB[0]) wall, not behind the head (the head is on the
    # window wall). Only where that wall is SOLID: from the lobby's return to the 0.16 m return at the window wall; none across the lobby
    # mouth (y < PB[1]).  Same slat (30 x 30 at 50 pitch, to 2.10 m) as the old head-wall feature.
    solid = [(w[1], w[3]) for w in F._walls(sp, "GF") if abs(w[2] - PB[0]) < 0.06 or abs(w[0] - PB[0]) < 0.06]
    y_lo, y_hi = PB[1] + 0.30, PB[3] - 0.16 - 0.03      # starts 0.30 m past the lobby mouth: the passage guard keeps the opening clear
    for k in range(int((y_hi - y_lo) / 0.05) + 1):
        ya = y_lo + k * 0.05
        if not any(a0 <= ya and ya + 0.03 <= a1 for a0, a1 in solid):
            continue
        faces += box_faces(PB[0], ya, 0.0, PB[0] + 0.03, ya + 0.03, 2.10)   # partial height (advisory M-HEADWALL)
    mesh("detail-headboard-slats", "oak", faces, "furniture", room="parents-bed",
         label="detail: oak slat feature wall (corridor-side wall of the parents' bedroom)", kind="wall-panel", element_ids=["furn-pb-bed"])
    op = sp["gf_opening"]
    gz = 0.0
    # Round-3 defect 4 (glass reads as a mirror): this guard was two ZERO-THICKNESS quads with a refractive
    # "glass-guard" (kind="glass") material -- exactly the ensuite bath-screen defect class. box_faces() gives
    # each return panel a real 10 mm closed volume (both faces + the four edges), same fix as the bath screen.
    GLASS_T = 0.01
    guard = (box_faces(op[0], op[3] - GLASS_T / 2, gz, op[2], op[3] + GLASS_T / 2, gz + 1.1) +
             box_faces(op[2] - GLASS_T / 2, op[1], gz, op[2] + GLASS_T / 2, op[3], gz + 1.1))
    mesh("detail-stair-guard", "glass-guard", guard, "furniture", room="stair-gf",
         label="detail: 1.1 m glass guard at the stair opening, 10 mm closed pane (required; not yet in the Revit model)", kind="glass-pane")
    # ---- G1 (lane SC): the model's other two guards, built from the spec (stair infill and cupboard follow the stair steel)
    from ..blender import g1_geometry as G1
    guards = {g["id"]: g for g in sp.get("guards", [])}
    for part in (G1.glass_guard(guards["guard-gf-terrace-edge"], box_faces, "detail-guard-gf-terrace-edge", "rail-gf-terrace-edge"),
                 G1.bar_guard(guards["guard-entrance-steps-patio-edge"], box_faces, "detail-guard-patio-steps-edge",
                              "rail-patio-steps-edge")):
        mesh(part.mesh_id, part.material, part.faces, part.group, room=part.room, label=part.label, kind=part.kind,
             element_ids=part.element_ids)
    # Luminaire fittings with a visible body on a host (lane SC): the vertical wardrobe strips stand on the wardrobe front
    # face, 20 x 12 mm, from the luminaire's own record. Geometry only (opal housing, no emission): the light is unchanged.
    for f in VL.design(lay):
        if f.kind == "VSTRIP" and not _vstrip_unhosted(f):
            out = 0.012 if f.aim[1] > 0 else -0.012            # stands proud of the face it is aimed away from
            mesh("detail-vstrip-" + f.id, "opal-strip",
                 box_faces(f.x - 0.01, min(f.y, f.y + out), f.z - f.length / 2, f.x + 0.01, max(f.y, f.y + out),
                           f.z + f.length / 2), "fixture",
                 room=f.room, label="ASSUMED vertical LED strip on the wardrobe front " + f.id, kind="led-strip",
                 element_ids=["lum-" + f.id])
    # ASSUMED construction details: open risers remain visible between the steel members.
    treads = sorted(([v / 1000.0 for v in b] for b in sp["stair"] if b[5] - b[2] < 300), key=lambda b: b[0])
    rail_near_y = stair_finished_y + SM.RAIL_CLEARANCE_M
    rail_far_y = rail_near_y + SM.RAIL_WIDTH_M
    open_y = treads[0][4]
    # The slab's existing upper surface is the basement stair floor finish.
    floor_faces = [list(f.points) for f in shell.faces if _normal(f.points)[2] > .5 and
                   all(abs(p[2] - LZ["B"]) < 1e-8 for p in f.points)]
    floor_host = Host("stair-basement-floor", "floor", (0, 0, LZ["B"]), (0, 0, 1),
                      Finish("existing-model-floor-finish; build-up unknown; elevation retained", 0))
    stair_hosts[floor_host.id] = floor_host
    diagnostic_meshes.append(dict(
        id="finish-stair-basement-floor-host", group="shell", material="travertine",
        room="stair-b", label="Existing basement floor face; no new thickness inferred",
        faces=floor_faces, part_kind="finish-layer", finished_host_id=floor_host.id,
        visibility={"camera": False}, diagnostic=True))
    for n, t in enumerate(treads):
        xa, ya, za, xb, yb, zb = t
        host = return_host if xa < return_end else stair_host
        bearing = box_faces(xa, SM.finished_y(host), max(za - .12, LZ["B"]),
                            min(xb, return_end) if host == return_host else xb, ya + STEEL.BEARING_OVER_M, za + .025)
        if xa < return_end < xb:
            bearing += box_faces(return_end, stair_finished_y, max(za - .12, LZ["B"]), xb, ya + STEEL.BEARING_OVER_M, za + .025)
        if n == len(treads) - 1:
            host = floor_host
        mesh("detail-stair-wall-stringer-%02d" % n, "black-metal",
             bearing, "fixture", room="stair-b",
             label="ASSUMED steel wall stringer and tread bearing; add to Revit", kind="stair-stringer",
             mounting=binding(MountItem("detail-stair-wall-stringer-%02d" % n), host, 0.0, "surface-mounted"))
        x = (xa + xb) / 2
        if n % 4 == 0:
            mesh("detail-stair-wall-rail-bracket-%02d" % n, "black-metal",
                 box_faces(x - 0.012, stair_finished_y, zb + 0.87, x + 0.012, rail_far_y, zb + 0.91),
                 "fixture", room="stair-b", label="ASSUMED wall handrail bracket; add to Revit", kind="rail-bracket",
                 mounting=binding(MountItem("detail-stair-wall-rail-bracket-%02d" % n), stair_host, 0.0, "surface-mounted"))

    def sloped_member(mid, y0, y1, offset, depth, label, *, kind, material="black-metal", mounting=None):
        # A continuous prism follows the tread nosing line; its offset is measured from that line.
        first, last = treads[0], treads[-1]
        x0, x1 = (first[0] + first[3]) / 2, (last[0] + last[3]) / 2
        z0, z1 = first[5] + offset, last[5] + offset
        a = [x0, y0, z0 - depth]; b = [x1, y0, z1 - depth]
        c = [x1, y1, z1]; d = [x0, y1, z0]
        e = [x0, y1, z0 - depth]; f = [x1, y1, z1 - depth]
        g = [x1, y0, z1]; h = [x0, y0, z0]
        mesh(mid, material, pane_faces([a, b, g, h], [e, f, c, d]), "fixture", room="stair-b",
             label=label, kind=kind)
        if mounting is not None:
            meshes[-1]["mounting"] = mounting

    sloped_member("detail-stair-open-stringer", open_y - STEEL.OPEN_STRINGER_M[0], open_y - STEEL.OPEN_STRINGER_M[1], -0.06, 0.15,
                  "ASSUMED continuous open-side steel stringer; add to Revit", kind="stair-stringer")
    sloped_member("detail-stair-wall-plate", stair_finished_y + SM.PLATE_CLEARANCE_M,
                  stair_finished_y + SM.PLATE_CLEARANCE_M + SM.PLATE_WIDTH_M, -0.06, 0.15,
                  "ASSUMED continuous wall stringer plate behind tread bearings; add to Revit", kind="wall-plate",
                  mounting=binding(MountItem("detail-stair-wall-plate"), stair_host, SM.PLATE_CLEARANCE_M, "wall-hung"))
    glass_spec = next(b for b in sp["balustrades"] if b["id"] == "stair-open-glass")
    rail_spec = next(b for b in sp["balustrades"] if b["id"] == "stair-wall-handrail")
    profile = glass_spec["nosing_profile"]
    # Three-tread laminated panels, with an open top edge. The 12 mm sheet
    # and the steel shoe are ASSUMED pending structural glass sizing.
    for k in range(0, len(profile) - 1, 3):
        a, b = profile[k], profile[min(k + 3, len(profile) - 1)]
        y0, y1 = open_y - 0.05, open_y - 0.038
        lo, hi = -0.07, glass_spec["height_above_nosing"]
        face = lambda yy: [[a[0], yy, a[2] + lo], [b[0], yy, b[2] + lo],
                           [b[0], yy, b[2] + hi], [a[0], yy, a[2] + hi]]
        # Round-3 defect 4: the old mesh was these same two faces with NO side edges -- open on all four
        # sides, so a refractive "glass-guard" ray entering the front face never hit a second interface and
        # rendered as a mirror (the same class as the bath screen). pane_faces() bridges the 12 mm gap already
        # present between y0/y1 into a watertight solid.
        mesh("detail-stair-glass-%02d" % k, "glass-guard", pane_faces(face(y0), face(y1)),
             "fixture", room="stair-b", label="ASSUMED frameless laminated stair glass panel, 12 mm closed pane", kind="glass-pane")
        # The polished-edge overlay sits on the box's own top face now; nudged out 1 mm so it does not
        # z-fight with that real geometry (it is "principled", not "glass" -- not subject to the closed-solid
        # guard, and was never the mirror defect).
        mesh("detail-stair-glass-edge-%02d" % k, "glass-edge",
             [[[a[0], y0, a[2] + hi + 0.001], [b[0], y0, b[2] + hi + 0.001],
               [b[0], y1, b[2] + hi + 0.001], [a[0], y1, a[2] + hi + 0.001]]], "fixture", room="stair-b",
             label="ASSUMED visible polished laminated-glass top edge", kind="glass-edge", surface=True, occupied_side=(0,0,1))
    sloped_member("detail-stair-glass-shoe", open_y - STEEL.GLASS_SHOE_M[0], open_y - STEEL.GLASS_SHOE_M[1], -0.04, 0.06,
                  "ASSUMED steel base shoe on open stringer", kind="glass-shoe")
    sloped_member("detail-stair-wall-handrail", rail_near_y, rail_far_y, 0.922, 0.044,
                  "wall-side wood handrail %.2f m above nosings" % rail_spec["height_above_nosing"],
                  kind="handrail", material="oak",
                  mounting=binding(MountItem("detail-stair-wall-handrail"), stair_host, SM.RAIL_CLEARANCE_M, "wall-hung"))
    # ---- G1 (lane SC): open-riser infill bars and the understair cupboard, clear of the steel members built above
    wall_side_y, open_side_y = G1.steel_clear_y(meshes)
    for part in [G1.riser_infill(sp, box_faces, wall_side_y, open_side_y)] + G1.understair_cupboard(sp, box_faces, wall_side_y, open_side_y):
        if part:
            mesh(part.mesh_id, part.material, part.faces, part.group, room=part.room, label=part.label, kind=part.kind,
                 element_ids=part.element_ids)
    # Unconditional validation of this first migrated package. Missing hosts
    # outside this package are also reported by the whole-scene verify guard.
    for member in meshes:
        if member["id"].startswith(("detail-stair-wall-stringer-", "detail-stair-wall-rail-bracket-")) or member["id"] in (
                "detail-stair-wall-plate", "detail-stair-wall-handrail"):
            failures = check_mesh(member, stair_hosts)
            if failures:
                raise ValueError("; ".join(failures))
    notes.append("Details added for the render: fluted walnut TV wall, oak headboard slats, glass guard at the stair "
                 "opening, cove ceilings.")
    notes.append("ASSUMED stair fixings: steel base shoe on the stringer holds three-tread frameless laminated glass "
                 "panels with visible polished edges; glass thickness 12 mm awaits structural design. The wall-side "
                 "wood handrail uses steel brackets. Risers remain open; coordinate fixings in Revit.")

    # ---- furniture (the checked layout), materials by type and part
    from .. import furniture as FG
    it_all = {i["id"]: i for i in F.layout(lay)}
    GEN = {"bed_double": ("bed_double", 1.05), "bed_small_double": ("bed_double", 0.95),
           "wardrobe": ("wardrobe", None), "bedside_table": ("bedside_table", None)}
    GEN_MAT = {"archpipe oak": "oak", "archpipe warm linen": "linen", "archpipe ivory bedding": "bedding-white",
               "archpipe muted taupe throw": "linen", "archpipe dark metal": "black-metal",
               "archpipe walnut": "walnut-grain-x", "archpipe taupe upholstery": "boucle", "archpipe tray lining": "linen"}
    generated = set()
    detailed = set()
    from . import villa_furniture_detail as FD
    gen_comps = {}
    tray_open, tray_closed = {}, []
    for f in F3.spec(lay):
        src = it_all.get(f["mark"])
        if src is not None and src["type"] in GEN and not str(src["room"]).startswith("parents-dressing"):
            kind, hh = GEN[src["type"]]
            comps = generated_components(src, kind, hh)
            z = LZ[f["level"]]
            by = {}
            mattress_top_mm = max((v[2] for c in comps if c["name"].endswith(":mattress")
                                   for v in c["vertices_mm"]), default=0)
            for c in comps:
                part = c["name"].split(":")[1]
                if part in ("duvet", "throw_base", "throw_fold"):
                    continue                                    # the cloth duvet replaces the sculpted one
                triangles = c["triangles"]
                vertices = c["vertices_mm"]
                if part.startswith("pillow"):
                    # A rounded rectangular pillow with a lofted face. The
                    # generator's ellipsoid gave Kids B two flat discs.
                    xx = [v[0] for v in vertices]; yy = [v[1] for v in vertices]
                    xa, xb, ya, yb = min(xx), max(xx), min(yy), max(yy)
                    rings = [(xa + 28, xb - 28, ya + 24, yb - 24, mattress_top_mm, 36),
                             (xa, xb, ya, yb, mattress_top_mm + 32, 55),
                             (xa, xb, ya, yb, mattress_top_mm + 95, 55),
                             (xa + 55, xb - 55, ya + 48, yb - 48, mattress_top_mm + 135, 42)]
                    vertices, triangles = FG._loft_rings(rings, 8)
                vs = [[v[0] / 1000.0, v[1] / 1000.0, z + v[2] / 1000.0] for v in vertices]
                if part.startswith("pillow") and f["mark"] in ("pb-bed", "kb-bed"):
                    # The reference's loose pillows stand against the headboard.
                    # Lean the existing authored cushion within the bed envelope;
                    # the base remains seated on the mattress. Dressing only.
                    axis = 1 if src["rot"] in (0, 180) else 0
                    lo = min(v[axis] for v in vs)
                    hi = max(v[axis] for v in vs)
                    seat_z = min(v[2] for v in vs)
                    head_at_hi = src["rot"] in (180, 90)
                    for v in vs:
                        rise = (v[axis] - lo) / max(hi - lo, 1e-6)
                        v[2] += 0.16 * (rise if head_at_hi else 1 - rise)
                    lift = min(v[2] for v in vs) - seat_z
                    for v in vs:
                        v[2] -= lift
                mat = GEN_MAT.get(c["material"]["name"], "oak")
                if part.startswith("pillow") and f["mark"] in ("pb-bed", "kb-bed"):
                    mat = "sage-fabric"
                if mat == "oak" and part == "frame":
                    mat = "oak-grain-x"
                # Keep pillows separate so their curved edges can be smoothed
                # without subdividing the mattress or the hard bed frame.
                key = (mat, part) if part.startswith("pillow") else (mat, "body")
                if part == "headboard-panel":
                    key = (mat, part)
                if part.startswith("tray-"):
                    # each tray is its own mesh; the tray on the world +x side (the vanity side) also gets a pulled-out copy (n18 shows it,
                    # hides the closed one). Local 'e' is world +x for a bed with rot 0 and world -x for rot 180 (R3), so pick by rotation.
                    key = (mat, "tray-" + part[-1])
                    if part.endswith("-" + ("e" if src["rot"] == 0 else "w")):
                        tray_open.setdefault(mat, []).extend(
                            [[[vs[t[i]][0] + JOINERY_TRAY_PULL, vs[t[i]][1], vs[t[i]][2]] for i in range(3)] for t in triangles])
                by.setdefault(key, []).extend(
                    [[vs[t[0]], vs[t[1]], vs[t[2]]] for t in triangles])
            for k, ((mat, part), faces) in enumerate(by.items()):
                if part == "tray-" + ("e" if src["rot"] == 0 else "w") and f["mark"] == "pb-bed":
                    tray_closed.append("furn-%s-%d" % (f["mark"], k))
                meshes.append(dict(id="furn-%s-%d" % (f["mark"], k), group="furniture", material=mat,
                                   room=f["room"], label=f["mark"] + (" dressing: pillow" if part.startswith("pillow") else ""),
                                   faces=faces, part_kind=bed_part_kind(part, mat, f["type"]),
                                   keep_object=True, subdivide=1 if part.startswith("pillow") else 0,
                                   bevel_m=0.003 if part.startswith("pillow") else 0))
            generated.add(f["mark"])
            gen_comps[f["mark"]] = comps
            for k, (mat, faces) in enumerate(sorted(tray_open.items()) if f["mark"] == "pb-bed" else []):
                meshes.append(dict(id=TRAY_OPEN_PREFIX + "%d" % k, group="furniture", material=mat, room=f["room"],
                                   label=f["mark"] + " east tray pulled out (n18 only)", faces=faces, part_kind=bed_part_kind("tray-e", mat, "bed_double"),
                                   keep_object=True, subdivide=0, bevel_m=0))
            continue
        z = LZ[f["level"]]
        # detailed render geometry inside the same checked envelope (villa_furniture_detail); boxes only where no
        # builder exists (shelving, screens, the shower tray)
        detail = None
        if "#" in f["mark"]:
            detail = FD.seat_parts(f, z)
        elif src is not None and FD.local_parts(src) is not None:
            detail = FD.world_parts(src, z)
            for name, b in zip(f["parts"], f["boxes"]):
                if name == "screen":
                    detail.setdefault("screen", []).extend(box_faces(b[0], b[1], z + b[2], b[3], b[4], z + b[5]))
        if detail is not None:
            by = {}
            names = {}
            expanded = []
            for part, faces in detail.items():
                if f["mark"] == "library-daybed" and part == "cushion":
                    # two cushions of one builder part: the schedule colours each (equal face counts, first then second)
                    h = len(faces) // 2
                    expanded += [(part, faces[:h], "fin-cushion-library-daybed-1"),
                                 (part, faces[h:], "fin-cushion-library-daybed-2")]
                else:
                    expanded.append((part, faces, part_material(f, part)))
            for part, faces, mat in expanded:
                if part in ("top", "shelf", "apron") and mat == "walnut":
                    mat = "walnut-grain-x"
                key = (mat, part if part == "microwave-glass" else "body")
                by.setdefault(key, []).extend(faces)
                names.setdefault(key, []).append(part)
            for k, ((mat, component), faces) in enumerate(by.items()):
                meshes.append(dict(id="furn-%s-%d" % (f["mark"].replace("#", "-"), k), group="furniture",
                                   material=mat, room=f["room"], label=f["mark"].split("#")[0] +
                                   (" ASSUMED island microwave drawer front" if component == "microwave-glass" else ""),
                                   faces=faces, part_kind=component_kind(f["type"], names[(mat, component)]),
                                   assembly_kind=f['type'],
                                   physical_components=names[(mat, component)],
                                   keep_object=True, subdivide=1 if mat in SOFT else 0,
                                   bevel_m=0.006 if mat in SOFT else 0.0015))
            detailed.add(f["mark"])
            continue
        parts = {}
        component_names = {}
        for part_index, (name, b) in enumerate(zip(f["parts"], f["boxes"])):
            if src is not None and src.get("partner") and f["type"] == "wardrobe" and name not in ("plinth", "divider", "back"):
                # The contents builder replaces envelopes, not the authored native payload.
                # Keep only actual structural boards here; no duplicate rails or solid contents bays.
                continue
            if f["mark"] == "gwc-shower" and name == "linear-drain":
                continue  # The bath-fitting record below owns the one visible drain.
            if f["type"] in ("under_stair_storage", "store_shelving") and name == "suitcase-handle":
                continue  # The outward handle is built from the suitcase's measured world box below.
            if f["type"] in ("under_stair_storage", "store_shelving") and name in ("storage-box", "tool-case", "suitcase"):
                xa, ya, za, xb, yb, zb = b[0], b[1], z+b[2], b[3], b[4], z+b[5]
                stem = "furn-%s-%s-%d" % (f["mark"].replace("#", "-"), name, part_index)
                material = part_material(f, name)
                if name == "suitcase":
                    # ASSUMED compact case: 550 x 350 x 300 mm maximum, fitted inside the existing bay.
                    cx, cy = (xa+xb)/2, (ya+yb)/2
                    half_w, half_d = min(.55, xb-xa)/2, min(.35, yb-ya)/2
                    xa, xb, ya, yb = cx-half_w, cx+half_w, cy-half_d, cy+half_d
                    zb = min(zb, za+.30)
                    mesh(stem, material, box_faces(xa, ya, za, xb, yb, zb-.018) +
                         box_faces(xa+.004, ya+.004, zb-.018, xb-.004, yb-.004, zb),
                         "furniture", room=f["room"], label="ASSUMED compact suitcase, up to 550 x 350 x 300 mm, with lid seam", kind="suitcase")
                    hx = (xa+xb)/2
                    handle = (round_tube((hx-.055, yb+.012, za+.16), (hx-.055, yb+.012, za+.21), .007) +
                              round_tube((hx-.055, yb+.012, za+.21), (hx+.055, yb+.012, za+.21), .007) +
                              round_tube((hx+.055, yb+.012, za+.21), (hx+.055, yb+.012, za+.16), .007))
                    mesh(stem+"-handle", "black-metal", handle, "furniture", room=f["room"],
                         label="ASSUMED outward suitcase carry handle", kind="suitcase-handle")
                    wheels = []
                    for xx in (xa+.035, xb-.035):
                        wheels += round_tube((xx, ya-.012, za), (xx, ya+.012, za), .025, 12)
                    mesh(stem+"-wheels", "black-metal", wheels, "furniture", room=f["room"],
                         label="ASSUMED suitcase wheels", kind="suitcase-wheel")
                else:
                    mesh(stem, material, box_faces(xa, ya, za, xb, yb, zb-.018) +
                         box_faces(xa-.003, ya-.003, zb-.018, xb+.003, yb+.003, zb),
                         "furniture", room=f["room"], label="ASSUMED lidded storage box", kind="storage-box")
                    mesh(stem+"-handle", "leather-brown",
                         round_tube(((xa+xb)/2-.045, yb+.003, (za+zb)/2),
                                    ((xa+xb)/2+.045, yb+.003, (za+zb)/2), .007),
                         "furniture", room=f["room"], label="ASSUMED box pull handle", kind="box-handle")
                continue
            mat = part_material(f, name)
            if f["mark"] == "gwc-shower" and name in ("wet-floor", "linear-drain"):
                # One millimetre visual offset avoids coplanar z-fighting with the shell floor;
                # the authored Revit wet finish and drain still top out at finished-floor level.
                b = (b[0], b[1], b[2], b[3], b[4], b[5] + (0.0015 if name == "linear-drain" else 0.001))
            if name in ("top", "shelf", "apron") and mat == "walnut":
                mat = "walnut-grain-x"
            key = (mat, name) if f["type"] in ("under_stair_storage", "store_shelving") else (mat, "body")
            parts.setdefault(key, []).extend(box_faces(b[0], b[1], z + b[2], b[3], b[4], z + b[5]))
            component_names.setdefault(key, []).append(name)
        for k, ((mat, name), faces) in enumerate(parts.items()):
            label = f["mark"].split("#")[0]
            if f["type"] in ("under_stair_storage", "store_shelving") and k:
                label += " " + name + (" dressing" if name in
                         ("vacuum-body", "vacuum-wand", "suitcase", "suitcase-handle", "storage-box",
                          "folded-linens", "tool-case") else "")
            # the level-access wet zone IS this wet finish (same placement and size as the model's wetzone element)
            wet = dict(element_ids=["furn-" + f["mark"], "wetzone-" + f["mark"]]) \
                if f["mark"] == "gwc-shower" and component_names[(mat, name)] == ["wet-floor"] else {}
            mesh("furn-%s-%d" % (f["mark"].replace("#", "-"), k), mat, faces, "furniture", room=f["room"],
                 label=label, kind=component_kind(f["type"], component_names[(mat, name)],
                                                fallback=name if name != "body" else f["type"]),
                 assembly_kind=f['type'],
                 physical_components=component_names[(mat, name)], **wet)
    # ---- WP4-A: real furniture models, replacing the procedural stand-in where a checked fit rule allows it.
    # Mapping id -> (asset, footprint (w, d), reference height for the +-5% guard, position, rot, room). The
    # reference height is the piece's own catalogue `h` for a whole item; this codebase's catalogue.py carries no
    # separate published height figure (width/depth/clearance only, see catalogue.py), so "the catalogue height"
    # of the task brief and "the piece's h" are the same field EXCEPT where `h` is documented and used elsewhere as
    # a top/mattress reference rather than overall height (pb-bed: duvet code at ~700 reads it as the mattress top;
    # the generated bed builder's own overall height, GEN["bed_double"][1] = 1.05 m, is the true reference here) and
    # the generated chair extras, whose spec entry has h=None -- their own generated envelope height is used.
    models, hidden_prefixes = [], set()
    WHOLE_ITEM_MODELS = {mark: asset for mark, asset in F.PRODUCT_ASSETS.items() if "#" not in mark and
                         not mark.startswith("rug-")}
    CHAIR_EXTRA_MODELS = (
        ("dining-table#chair-", "sf_dining_chair_curved_armchair"),
        ("ka-desk-1#chair-", "sf_kidschair_oak"), ("ka-desk-2#chair-", "sf_kidschair_oak"),
        ("kb-desk#chair-", "sf_kidschair_oak"),
        ("study-desk#chair-", "modern_arm_chair_01"), ("study-adult-desk#chair-", "modern_arm_chair_01"),
    )

    def place_model(mark, asset, w, d, href, cx, cy, z, rot, room, selected=True, rejection=""):
        bounds = MANIFEST_BOUNDS.get(asset)
        fit = fit_uniform_scale(w, d, href, bounds, aspect_tol=0.02, height_tol=0.05)
        is_bed = it_all.get(mark, {}).get("type", "").startswith("bed_")
        if is_bed:
            from archpipe.beds import fit_bed
            piece = it_all[mark]
            asset_record = next(p for p in json.loads(_MANIFEST_PATH.read_text())['props'] if p['id']==asset)
            bounds = asset_record.get('measured_bounds_m', bounds)
            # Client 2026-10-08: actual mattress size, no whole-frame fit scale.
            from archpipe.beds import model_mattress_bounds, model_native_bounds, unit_scale
            contract = dict(asset_record, role='bed', scale=unit_scale(asset_record.get('unit_evidence')), position=[0,0,0], rotation_deg=[0,0,0])
            mattresses = None
            if asset_record.get('review_geometry'):
                mattresses = model_mattress_bounds(contract)
                bounds = model_native_bounds(contract)
            fit = fit_bed(bounds, piece["w"], piece["d"], None, MANIFEST_FRONTS.get(asset),
                asset_record.get('length_axis'), mattress_bounds=mattresses,
                scale=F.product(asset)["scale"], unit_evidence=asset_record.get('unit_evidence'),
                required_berths=piece.get('berths',1))
        elif selected:
            fit["scale"] = F.product(asset)["scale"]
            fit["ok"] = True
        prefix = "furn-" + mark.replace("#", "-") + "-"
        entry = {"mark": mark, "asset": asset, "footprint_w": round(w, 3), "footprint_d": round(d, 3),
                 "reference_h": round(href, 3), "scale": round(fit.get("scale", 0), 5),
                 "aspect_mismatch": round(fit.get("aspect_mismatch", 0), 3),
                 "height_err": round(fit.get("height_err", 0), 3), "ok": fit["ok"] and selected,
                 "reason": (fit["reason"] if is_bed and not fit["ok"] else
                            rejection or fit.get("reason", "fits"))}
        if fit["ok"] and selected:
            front = MANIFEST_FRONTS.get(asset)
            yaw = model_yaw(rot, front)
            models.append({"id": "model-" + mark.replace("#", "-"), "asset": asset,
                           "position": [round(cx, 3), round(cy, 3), round(z, 3)],
                           "rotation_deg": [0, 0, yaw], "layout_rotation_deg": float(rot),
                           "front_axis": front, "scale": round(fit["scale"], 5),
                           "footprint_w": round(w, 3), "footprint_d": round(d, 3),
                           "reference_h": round(href, 3),
                           "replaces": prefix, "room": room,
                           "label": "furniture model: " + asset})
            if is_bed:
                # Activating a fitting bed also activates the actual-face and
                # bedding contracts. Missing review data fails before hiding
                # the procedural fallback or starting any simulation.
                from archpipe.beds import require_bed_geometry
                models[-1].update(role='bed',native_bounds=bounds,
                    position=[float(cx),float(cy),float(z)],
                    footprint_w=float(w),footprint_d=float(d),
                    orientation_evidence=asset_record.get('orientation_evidence'),
                    neutral_review=asset_record.get('neutral_review'),
                    review_geometry=asset_record.get('review_geometry'),
                    mattress_bindings=asset_record.get('mattress_bindings'),
                    length_axis=asset_record.get('length_axis'),
                    planned_mattress_m=[piece['w'],piece['d']],
                    required_berths=piece.get('berths',1),
                    unit_evidence=asset_record.get('unit_evidence'),
                    omitted_meshes=asset_record.get('omitted_meshes',[]),
                    contents_review=asset_record.get('contents_review'))
                require_bed_geometry(models[-1])
            hidden_prefixes.add(prefix)
        return entry

    fit_report = []
    for mark, asset in WHOLE_ITEM_MODELS.items():
        piece = it_all[mark]
        q = F.footprint(piece)
        href = piece.get("product_h", F.PRODUCT[mark]["h"])
        fit_report.append(place_model(mark, asset, q[2] - q[0], q[3] - q[1], href, piece["cx"], piece["cy"],
                                      LZ[piece["level"]], piece["rot"], piece["room"],
                                      selected=piece.get("product") == asset,
                                      rejection=piece.get("product_rejected", "")))
    chair_checks = list(F.layout(lay))
    chair_baseline = F.check(chair_checks, lay, _extended=True)
    for f in F3.spec(lay):
        for prefix_key, asset in CHAIR_EXTRA_MODELS:
            if f["mark"].startswith(prefix_key):
                env = f["envelope"]
                table_mark = prefix_key.split("#")[0]
                table = it_all.get(table_mark)
                cx, cy = (env[0] + env[3]) / 2, (env[1] + env[4]) / 2
                rot = table["rot"] if table is not None else 0
                p = F.product(asset)
                proxy = F.item(f["mark"], f["room"], "armchair", cx, cy, rot,
                               w=p["w"], d=p["d"], h=p["h"], why="candidate product chair")
                proxy["level"] = f["level"]
                trial = F.check(chair_checks + [proxy], lay, _extended=True)
                new = [(key, problem) for key, row in trial.items() for problem in row["problems"]
                       if problem not in chair_baseline[key]["problems"]]
                selected = not new
                if selected:
                    chair_checks.append(proxy)
                    chair_baseline = trial
                w, d = (p["d"], p["w"]) if rot in (-90, 90) else (p["w"], p["d"])
                fit_report.append(place_model(f["mark"], asset, w, d, p["h"], cx, cy, LZ[f["level"]],
                                              rot, f["room"], selected=selected,
                                              rejection=("%s: %s" % new[0]) if new else ""))
                break
    notes.append("WP4b product fit report (piece -> asset, fits all furnishing checks or keeps the procedural stand-in "
                 "and why): " + "; ".join("%s -> %s: %s" % (r["mark"], r["asset"], "fits" if r["ok"] else r["reason"])
                                          for r in fit_report))

    # rugs (design: soft floor where people sit)
    for rid, anchor, (w, d) in (("lounge", "lounge-coffee", (3.1, 2.0)), ("living", "living-coffee", (2.6, 2.4)),
                                ("parents-bed", "pb-bed", (2.2, 2.6))):
        q = F.footprint(it[anchor])
        cx, cy = (q[0] + q[2]) / 2, (q[1] + q[3]) / 2
        z = LZ[lay["rooms"][rid]["level"]] + 0.012
        # WP4-A: sf_rug_round_jute is round, so it only suits a footprint close to square (<=15% aspect, ASSUMED
        # threshold for "a round rug suits it") -- the lounge rug (3.1 x 2.0, 55%) stays procedural regardless of
        # the box fit; only the roughly-square footprints get a fit attempt (no catalogue height for a rug, so the
        # guard is footprint-only here).
        asset = "sf_rug_round_jute" if abs(w - d) / min(w, d) <= 0.15 else None
        placed = False
        if asset:
            p = F.PRODUCT["rug-living"]
            if p["w"] <= w + 0.020 and p["d"] <= d + 0.020:
                models.append({"id": "model-rug-" + rid, "asset": asset,
                               "position": [round(cx, 3), round(cy, 3), round(z - 0.012, 3)],
                               "rotation_deg": [0, 0, 0.0], "layout_rotation_deg": 0.0,
                               "front_axis": MANIFEST_FRONTS[asset], "scale": round(p["scale"], 5),
                               "footprint_w": round(p["w"], 3), "footprint_d": round(p["d"], 3),
                               "reference_h": round(p["h"], 3),
                               "replaces": "rug-" + rid, "room": rid, "decimate_ratio": 0.05,
                               "label": "furniture model: " + asset})
                hidden_prefixes.add("rug-" + rid)
                placed = True
        rug_kwargs = ({"visibility": {"camera": False, "shadow": False, "diffuse": False,
                                       "glossy": False, "transmission": False}} if placed else {})
        mesh("rug-" + rid, RUG_MATERIAL.get(rid, "rug"), box_faces(cx - w / 2, cy - d / 2, z - 0.01, cx + w / 2, cy + d / 2, z),
             "furniture", room=rid, label="rug-" + rid, **rug_kwargs, kind="rug")
    # client cushion schedule (2026-11-23): scatter cushions and a folded throw per sofa / daybed, each in its scheduled
    # fabric colour and format. Procedural, support-safe (resting on the seat, against the back cushion); no new asset.
    from ..interior import soft_dressing as SD
    for sid_, (k_, throw_side_) in SOFA_SCHEDULE.items():
        sofa_ = it[sid_]
        n_ = 1
        cush_ = []
        while "cushion-%s-%d" % (k_, n_) in CHOSEN["slots"]:
            fm_ = CHOSEN["slots"]["cushion-%s-%d" % (k_, n_)]["item"]["product"]["format_mm"]
            cush_.append(SD.lumbar(fm_["w"], fm_["l"]))
            n_ += 1
        if sofa_["type"] == "daybed_nook":
            cush_ = []                       # the daybed's two cushions are its own builder parts (coloured above)
        thr_ = CHOSEN["slots"]["throw-" + k_]["item"]["product"]["format_mm"]
        base_z_ = LZ[lay["rooms"][sofa_["room"]]["level"]]
        daybed_ = sofa_["type"] == "daybed_nook"
        # a sofa that a library model replaced has its own seat: measured from the model's mesh (sf_minotti_sofa: seat top
        # 0.48 m, back cushion face 0.06 m in front of the centre at 0.6 m, arms 0.22 m, lean 30 deg so a 0.58 m cushion stays under the 0.89 m back); a procedural sofa
        # uses the builder's own numbers (villa_furniture_detail._sofa)
        on_model_ = any(m_.get("replaces") == "furn-%s-" % sid_ for m_ in models)
        geo_ = (dict(seat=0.48, back_v=0.06, arm=0.22, alpha0=30.0, throw_v=0.33, throw_yaw=90.0) if on_model_ else
                dict(seat=sofa_["h"] if daybed_ else 0.44, back_v=-sofa_["d"] / 2 + (0.0 if daybed_ else 0.27), arm=0.16,
                     alpha0=24.0, throw_v=None, throw_yaw=6.0))
        parts_ = SD.seat_dressing((sofa_["cx"], sofa_["cy"]), generator_rotation(sofa_["rot"]), sofa_["w"], sofa_["d"],
                                  base_z_ + geo_["seat"], geo_["back_v"], geo_["arm"], cush_, (thr_["w"], thr_["l"]),
                                  throw_side=0 if daybed_ else throw_side_, alpha0=geo_["alpha0"],
                                  throw_v=geo_["throw_v"], throw_yaw=geo_["throw_yaw"])
        for kind_, i_, faces_ in parts_:
            mat_ = ("fin-cushion-%s-%d" % (k_, i_ + 1)) if kind_ == "cushion" else "fin-throw-" + k_
            mesh("dress-%s-%s-%d" % (kind_, sid_, i_), mat_, faces_, "dressing", room=sofa_["room"],
                 label="dressing: scheduled %s on %s" % (kind_, sid_), kind="pillow", keep_object=True)
    notes.append("Rugs in the lounge, garden living, parents' bedroom and kids room A (ASSUMED); the lounge and "
                 "bedroom/kids rugs are rectangular procedural stand-ins (sf_rug_round_jute is round and only the "
                 "living rug's footprint is close enough to square to suit it).")
    MODEL_CREDITS = sorted({m["asset"] for m in models})
    if MODEL_CREDITS:
        notes.append("WP4b furniture model credits: " + "; ".join(F.product(a)["credit"]
            for a in MODEL_CREDITS))
    # Hide (not delete) every mesh the fit rule actually replaced: dressing cloth colliders (duvets) match
    # "furn-<mark>-" object names directly (villa_scene.build_curtains/duvets), so the procedural geometry must stay
    # in the scene as a Blender object, just invisible to camera/shadow/diffuse/glossy/transmission rays.
    if hidden_prefixes:
        hide_vis = {"camera": False, "shadow": False, "diffuse": False, "glossy": False, "transmission": False}
        for m in meshes:
            if any(m["id"] == p or m["id"].startswith(p) for p in hidden_prefixes):
                m["visibility"] = hide_vis

    from archpipe.beds import label_fallbacks
    label_fallbacks(meshes, it_all.values(),
                    [r["mark"] for r in fit_report if r["ok"]])
    notes.append("BEDS: the parents' bed is custom joinery (client 2026-11-26: walnut deck with a push-to-open tray in each side rail, "
                 "50 mm walnut-and-upholstery headboard; runner basis Blum MOVENTO 760H NL 270 with TIP-ON, ASSUMED until ordered). "
                 "PROCEDURAL BED FALLBACK (stand-in) retained for both kids' rooms and library "
                 "daybed until a measured, uniformly fitting, neutral-preview-reviewed model is available. "
                 "Per-part fallback_label records the disclosure without changing view subject identity.")

    cloth = []
    # ---- dressing: clothes on the dressing rails, duvets and pillows on the beds (NOT design)
    from . import garments
    dressing_wardrobes = [w for w in it.values() if w.get("partner") and w["type"] == "wardrobe"]
    garment_modules = []
    notes.append("Dressing contents: owned procedural appearances; colours, spacing, forms and unsourced "
                 "drops ASSUMED. Neufert 1980 p.74 Fig.6 dress/jacket drops. Closed drawers retain hidden contents.")
    for bid, duvet in (("pb-bed", "bedding-white"), ("kb-bed", "sage-fabric"), ("ka-loft-1", "bedding-white"),
                      ("ka-loft-2", "bedding-white")):
        b_ = it[bid]
        q = F.footprint(b_)
        z = LZ["GF"] + (b_["mattress_top"] if b_.get("loft") else 0.40 if b_["h"] >= 1.5 else b_["h"])
        if b_["rot"] in (0, 180):
            head = q[1] if b_["rot"] == 0 else q[3]
            s_ = 1 if b_["rot"] == 0 else -1
            ya, yb_ = sorted((head + s_ * 0.55, (q[3] + 0.02) if s_ > 0 else (q[1] - 0.02)))
            dv = box_faces(q[0] - 0.03, ya, z, q[2] + 0.03, yb_, z + 0.07)
            n = 2 if q[2] - q[0] > 1.1 else 1
            wpil = (q[2] - q[0] - 0.1) / n
            pil = []
            for k in range(n):
                xa = q[0] + 0.05 + k * wpil
                ya2, yb2 = sorted((head + s_ * 0.08, head + s_ * 0.48))
                pil.append(box_faces(xa + 0.02, ya2, z, xa + wpil - 0.02, yb2, z + 0.14))
        else:
            head = q[0] if b_["rot"] == -90 else q[2]
            s_ = 1 if b_["rot"] == -90 else -1
            xa, xb = sorted((head + s_ * 0.55, (q[2] + 0.02) if s_ > 0 else (q[0] - 0.02)))
            dv = box_faces(xa, q[1] - 0.03, z, xb, q[3] + 0.03, z + 0.07)
            xa2, xb2 = sorted((head + s_ * 0.08, head + s_ * 0.48))
            pil = [box_faces(xa2, q[1] + 0.07, z, xb2, q[3] - 0.07, z + 0.14)]
        if b_.get("loft"):                  # client 2026-11-25 loft beds: an inflated pillow shell at the head, not a box (box = refused proxy)
            from ..interior import soft_dressing as SD_
            xc_, yc_ = (q[0] + q[2]) / 2, head + s_ * 0.28
            v_, t_ = SD_.pillow(480, 340, 110, seed=11)
            pil = [SD_._world(v_, t_, lambda x, y, z, xc_=xc_, yc_=yc_, z_=z: [xc_ + x / 1000.0, yc_ + y / 1000.0, z_ + z / 1000.0])]
        # the duvet is CLOTH, draped by the renderer onto the bed's own parts (render review: box duvets read as
        # rigid slabs). Its cut follows the bedroom standard (photoreal.cloth_bedding): from 0.55 m below the head
        # to 0.30 m OVER THE FOOT, mattress width + 0.30 m each side, so both the sides and the foot hang. The first
        # villa cut stopped 20 mm past the foot and the stiff lip stood out flat ("duvet flying on the end",
        # client 2026-09-27). A bunk's duvet stays 50 mm inside its frame on every side (the rail and posts).
        bunk = b_["h"] >= 1.5
        # 0.26 m drop (the bedroom's 0.30 was on a higher mattress): on these 0.48-0.53 m mattresses a 0.30 m drop on
        # two sides draped the foot corners to 30-50 mm off the floor (render_qa cloth_plausible, draft 12)
        over, foot_over = (-0.05, -0.05) if bunk else (0.26, 0.26)
        if bid == "pb-bed":
            # Client 2026-11-25 (slim headboard, no built-out wall): the foot route round the bed is 0.80 m between the
            # mattress foot and the south wall (0.75 m required, UK AD M 2.25a), and the floating ledges stand beside the
            # mattress at its top height, so the duvet is cut to end level with the bed foot and 0.03 m past the sides (it
            # hung 0.155 m past the foot and 0.16 m past the west side, measured) and rests on the ledges.
            over, foot_over = PB_DUVET_OVER, PB_DUVET_FOOT
        axis = "y" if b_["rot"] in (0, 180) else "x"
        if axis == "y":
            head = q[1] if b_["rot"] == 0 else q[3]
            foot = q[3] if b_["rot"] == 0 else q[1]
            a0, a1 = q[0], q[2]
        else:
            head = q[0] if b_["rot"] == -90 else q[2]
            foot = q[2] if b_["rot"] == -90 else q[0]
            a0, a1 = q[1], q[3]
        s_ = 1 if foot > head else -1
        start = head + s_ * 0.55
        mspan = sorted((head, foot))
        if bid in gen_comps:
            # the generated bed's own mattress top and pillow edge (it is built taller than the plan's h): the sheet
            # starts 20 mm beyond the pillows, 60 mm over the real mattress, never inside the pillows
            byname = {c["name"].split(":")[1]: c["vertices_mm"] for c in gen_comps[bid]}
            z = LZ["GF"] + max(v[2] for v in byname["mattress"]) / 1000.0
            k_ = 1 if axis == "y" else 0
            pil_edge = [v[k_] / 1000.0 for n_, vs in byname.items() if n_.startswith("pillow") for v in vs]
            start = (max(pil_edge) if s_ > 0 else min(pil_edge)) + s_ * 0.02
            # coverage is judged on the MATTRESS, not the footprint with its headboard zone (the check read 63 % of
            # the footprint where the duvet covered ~72 % of the mattress)
            mv = [v[k_] / 1000.0 for v in byname["mattress"]]
            mspan = [min(mv), max(mv)]
        end = foot + s_ * foot_over
        length, width = abs(end - start), (a1 - a0) + 2 * over
        mid_l, mid_w = (start + end) / 2, (a0 + a1) / 2
        center = [mid_w, mid_l] if axis == "y" else [mid_l, mid_w]
        size = [width, length] if axis == "y" else [length, width]
        pin = [axis, start, 0.03]
        cut = dict(foot_overhang_m=foot_over, side_overhang_m=over, head_to_pin_m=0.55)
        cloth.append(dict(id="duvet-" + bid, material=duvet, colliders=["furn-" + bid + "-", "furn-" + bid + "side-", "dress-pillow-" + bid],
                          center=center, size=size, z_start=round(z + 0.08, 3), pin=pin, frames=60, mass=0.4,
                          bending=0.6, loft=0.018, thickness=0.05, cut=cut, bunk=bunk, mattress_top=round(z, 3),
                          mattress_span=mspan, length_axis=axis,
                          label="dressing: duvet (cloth)"))
        if bid == "pb-bed":
            # The bedroom reference has a loose runner at the foot. It is
            # dressing, draped onto this bed's actual cloth duvet.
            throw_center = list(center)
            throw_center[1 if axis == "y" else 0] = foot - s_ * 0.38
            # scheduled MYRULL throw 1300 x 1700 mm, folded in three: 1.3 m across the foot, 0.57 m deep
            throw_size = [1.3, 1.7 / 3] if axis == "y" else [1.7 / 3, 1.3]
            cloth.append(dict(id="throw-" + bid, material="fin-throw-parents-bed", colliders=["cloth-duvet-" + bid],
                              center=throw_center, size=throw_size, z_start=round(z + 0.22, 3),
                              frames=40, mass=0.8, bending=4.0, thickness=0.012,
                              label="dressing: woven bed throw (cloth)"))
        if bunk and not b_.get("loft"):                    # the upper bunk has its own duvet
            cloth.append(dict(id="duvet-" + bid + "-upper", material=duvet, colliders=["furn-" + bid + "-"],
                              center=center, size=size, z_start=round(LZ["GF"] + 1.40 + 0.08, 3), pin=pin,
                              frames=60, mass=0.4, bending=0.6, loft=0.018, thickness=0.05, cut=cut, bunk=True,
                              mattress_span=sorted((head, foot)), length_axis=axis,
                              mattress_top=round(LZ["GF"] + 1.40, 3), label="dressing: duvet (cloth)"))
        for k, pf in enumerate(pil if bid not in generated else []):
            mesh("dress-pillow-%s-%d" % (bid, k), "bedding-white", pf, "dressing", room=b_["room"],
                 label="dressing: pillow", kind="pillow")
    # the parents' bed (a library model, simulated duvet): the three scheduled cushions stand in front of the sleeping pillows on
    # the duvet (lower edge at the mattress top, inside the soft duvet, so it is grounded for render_support), the lumbar one in front. Positions are
    # measured from the bed item (head at local -y); the duvet's pinned edge is 0.03 m past the pillow front.
    bed_ = it["pb-bed"]
    bed_z_ = next(c_ for c_ in cloth if c_["id"] == "duvet-pb-bed")["mattress_top"] - 0.004      # the cushion's lower edge sinks into the duvet to the mattress: grounded for render_support
    for k_, (u_, v_, al_, yaw_) in enumerate(((-0.45, -0.17, 24.0, -6.0), (0.45, -0.17, 24.0, 5.0), (0.0, 0.00, 36.0, 0.0))):
        fm_ = CHOSEN["slots"]["cushion-parents-bed-%d" % (k_ + 1)]["item"]["product"]["format_mm"]
        mesh("dress-cushion-pb-bed-%d" % k_, "fin-cushion-parents-bed-%d" % (k_ + 1),
             SD.leaning_cushion(bed_["cx"], bed_["cy"], generator_rotation(bed_["rot"]), u_, v_, bed_z_,
                                *SD.lumbar(fm_["w"], fm_["l"]), al_, yaw_),
             "dressing", room=bed_["room"], label="dressing: scheduled cushion on pb-bed", kind="pillow", keep_object=True)
    notes.append("Dressing: clothes on the dressing rails, duvets and pillows on the beds (not design).")
    notes.append("ASSUMED furniture detailing: crowned sofa and chair cushions, rounded arms, exposed plinth and "
                 "legs, and the bunk ladder on its open side; product and fixing details require Revit coordination. "
                 "Rectangular lofted bed pillows are dressing, not specified products.")
    notes.append("ASSUMED joinery details: slim walnut frames and clear architectural glass on the library cabinets, "
                 "open timber shelves, upholstered daybed mattress and loose cushions, two ergonomic cinema task "
                 "chairs, microwave drawer in the island, and cleaning-storage doors below the folding counter. "
                 "Book props are labelled dressing; all builder vertices are checked against their authored envelopes.")
    notes.append("By day the basement rooms are shown in the lighting design's Day scene (ambient 100 %, accent 50 %; a basement is "
                 "used with lights on by day); bathrooms by day have their lights on; other ground-floor day "
                 "views are daylight only.")

    # ASSUMED appliance stand-ins: all sit on checked worktops or within the scheduled tall column.
    def appliance(mid, support, lx, ly, z0, sx, sy, h, mat="black-metal"):
        item = it_all[support]
        wx, wy, _ = FD.to_world_point(item, lx, ly, 0, LZ[item["level"]])
        mesh(mid, mat, box_faces(wx - sx / 2, wy - sy / 2, LZ[item["level"]] + z0,
                                 wx + sx / 2, wy + sy / 2, LZ[item["level"]] + z0 + h),
             "fixture", room=item["room"], label="ASSUMED appliance: " + mid + "; add to Revit", kind="appliance-front",
             element_ids=["furn-" + support])

    def coffee_machine(mid, support, lx, ly):
        item = it_all[support]
        x, y, _ = FD.to_world_point(item, lx, ly, 0, LZ[item["level"]])
        floor = LZ[item["level"]] + 0.90
        shell_vertices, shell_tris = FG._loft_rings([
            (x-.075, x+.075, y-.09, y+.08, floor+.012, .022),
            (x-.085, x+.085, y-.09, y+.08, floor+.055, .026),
            (x-.085, x+.085, y-.09, y+.08, floor+.215, .026),
            (x-.060, x+.060, y-.077, y+.062, floor+.265, .025)], 8)
        mesh(mid + "-body", "black-metal",
             [[shell_vertices[i] for i in tri] for tri in shell_tris], "fixture", room=item["room"],
             label="ASSUMED rounded coffee machine housing; add to Revit", keep_object=True,
             bevel_m=0.003, subdivide=1, kind="appliance-housing", element_ids=["furn-" + support])
        for suffix, material, bounds in (
            ("drip-tray", "black-metal", (x-.078, y+.075, floor, x+.078, y+.11, floor+.018)),
            ("spout", "brass", (x-.018, y+.072, floor+.115, x+.018, y+.108, floor+.145)),
            ("water-tank", "glass-guard", (x-.063, y-.108, floor+.055, x+.063, y-.088, floor+.235)),
        ):
            mesh(mid + "-" + suffix, material, box_faces(*bounds), "fixture", room=item["room"],
                 label="ASSUMED coffee machine " + suffix + "; add to Revit", bevel_m=0.005,
                 kind={"water-tank": "glass-pane", "drip-tray": "appliance-tray", "spout": "appliance-spout"}[suffix],
                 element_ids=["furn-" + support])

        from .attached_assembly import bind
        bind(dict(meshes=meshes), mid+"-body", [mid+"-"+suffix for suffix in ("drip-tray", "spout", "water-tank")])

    coffee_machine("appliance-coffee-main", "k-run", 0.775, -0.14)
    coffee_machine("appliance-coffee-dirty", "dk-run", -0.90, 0)
    island = it_all["k-island"]
    hob = next((a, b) for kind, a, b in F3._local_modules(island) if kind == "single-induction")
    hx, hy, _ = FD.to_world_point(island, sum(hob) / 2, 0, 0, LZ["B"])
    # ASSUMED compact downdraft behind the one cooking zone: a ceiling hood over the island shaded its task downlights (the in-scene
    # measurement read 117 lx of 500 on the prep side) and blocked the view across the kitchen
    ztop_i = LZ["B"] + island["h"]
    ax_ = 0 if island["rot"] in (0, 180) else 1
    back = -1 if island["rot"] in (0, 90) else 1
    if ax_ == 0:
        vent = box_faces(hx - 0.175, hy + back * 0.30 - 0.04, ztop_i, hx + 0.175, hy + back * 0.30 + 0.04, ztop_i + 0.012)
    else:
        vent = box_faces(hx + back * 0.30 - 0.04, hy - 0.175, ztop_i, hx + back * 0.30 + 0.04, hy + 0.175, ztop_i + 0.012)
    mesh("appliance-downdraft-island", "black-metal", vent, "fixture", room="kitchen",
         label="ASSUMED 350 mm downdraft local capture for cooking fumes from single induction zone; duct/discharge pending", kind="vent-slot",
         element_ids=["furn-k-island"])
    dirty = it_all["dk-run"]
    hob = next((a, b) for kind, a, b in F3._local_modules(dirty) if kind == "hob")
    hx, hy, _ = FD.to_world_point(dirty, sum(hob) / 2, 0, 0, LZ["B"])
    wall_y = F.clear_rect(lay, "dirty-kitchen")[3]   # finished wall face, not the room rect (the wall centre)
    # The duct terminates at the rendered soffit, which is lower under the
    # ramp than a room's nominal ceiling height.
    from . import render_support as SUP
    tris, owners = SUP._triangles([m for m in meshes if m["group"] in ("shell", "context")])
    soffit = SUP._Surfaces(tris, owners)
    hits = []
    for t in soffit.t[soffit.down & (soffit.lo[:, 0] <= hx) & (hx <= soffit.hi[:, 0]) &
                      (soffit.lo[:, 1] <= wall_y - 0.08) & (wall_y - 0.08 <= soffit.hi[:, 1])]:
        (ax, ay, az), (bx, by_, bz), (cx, cy, cz) = t
        px, py = hx, wall_y - 0.08
        den = (by_ - cy) * (ax - cx) + (cx - bx) * (ay - cy)
        if abs(den) < 1e-12:
            continue
        u = ((by_ - cy) * (px - cx) + (cx - bx) * (py - cy)) / den
        v = ((cy - ay) * (px - cx) + (ax - cx) * (py - cy)) / den
        if min(u, v, 1-u-v) >= -1e-6:
            zz = u*az + v*bz + (1-u-v)*cz
            if zz > -0.98:
                hits.append(zz)
    if not hits:
        raise ValueError("Dirty-kitchen hood has no rendered soffit above it")
    hood_top = min(hits)
    mesh("appliance-hood-dirty-canopy", "black-metal", box_faces(hx - 0.34, hy - 0.27, -1.05,
         hx + 0.34, wall_y, -0.98), "fixture", room="dirty-kitchen",
         label="ASSUMED wall cooker hood canopy; add to Revit", kind="appliance-housing", element_ids=["furn-dk-run"])
    mesh("appliance-hood-dirty-chimney", "black-metal", box_faces(hx - 0.115, wall_y - 0.16, -0.98,
         hx + 0.115, wall_y, hood_top), "fixture", room="dirty-kitchen",
         label="ASSUMED cooker hood duct to rendered soffit; add to Revit", kind="duct", element_ids=["furn-dk-run"])
    from .attached_assembly import bind
    bind(dict(meshes=meshes), "appliance-hood-dirty-canopy", ["appliance-hood-dirty-chimney"])
    for basin_id in ("gwc-basin", "fb-basin", "pe-basin"):
        basin = it_all[basin_id]
        width = min(basin["w"] - 0.04, 0.78)
        back = -basin["d"] / 2
        bounds = F3.to_world(basin, (-width/2, back, basin["h"] + 0.20,
                                      width/2, back + 0.012, basin["h"] + 0.95))
        mesh("mirror-" + basin_id, "silvered-mirror",
             box_faces(bounds[0], bounds[1], LZ[basin["level"]] + bounds[2],
                       bounds[3], bounds[4], LZ[basin["level"]] + bounds[5]),
             "fixture", room=basin["room"], label="ASSUMED silvered wall mirror over " + basin_id + "; add to Revit", kind="mirror-panel")
    notes.append("ASSUMED deck-mounted brass bath mixer and spout, three silvered vanity mirrors, coffee machine "
                 "bodies with trays, spouts and water tanks, and dirty-kitchen canopy and duct; coordinate with Revit.")
    notes.append("ASSUMED kitchen products: two worktop coffee machines, island microwave drawer and "
                 "dirty-kitchen integrated fridge and oven (cleaning "
                 "storage moves below the folding counter), island downdraft extractor and dirty-kitchen wall hood. "
                 "Both run sinks and taps are procedural geometry. Product choices and services go into Revit.")

    # The shell cutter in villa_daylight has already removed the hatch from
    # BOTH faces of the shared wall. These are its visible jambs and shutter.
    for h in sp["hatches"]:
        z0, z1 = LZ[h["level"]] + h["sill"], LZ[h["level"]] + h["head"]
        xa, xb, yy = h["x0"], h["x1"], h["y"]
        for part, bounds in (("sill", (xa, yy - 0.05, z0 - 0.018, xb, yy + 0.05, z0)),
                             ("head", (xa, yy - 0.05, z1, xb, yy + 0.05, z1 + 0.018)),
                             ("left", (xa - 0.018, yy - 0.05, z0, xa, yy + 0.05, z1)),
                             ("right", (xb, yy - 0.05, z0, xb + 0.018, yy + 0.05, z1))):
            mesh("detail-hatch-" + part, "garden-sandstone", box_faces(*bounds), "shell",
                 label="ASSUMED stone pass-through " + part + " reveal", kind="finish-layer")
        b = h["shutter_box"]
        mesh("detail-hatch-shutter-box", "greige-lacquer",
             box_faces(b[0], b[1], LZ[h["level"]] + b[2], b[3], b[4], LZ[h["level"]] + b[5]),
             "fixture", room="kitchen", label="ASSUMED roll-up shutter housing, raised open by day", kind="shutter-housing")
    for p in sp["pocket_buildouts"]:
        d = next(d for d in sp["doors"] if d.get("sliding") and d["level"] == p["level"])
        for k in range(d["leaf_count"]):
            x0, x1 = d["pocket_span"]
            y = d["y"] + (k - 1) * 0.026
            mesh("detail-pocket-panel-%d" % k, "door-oak",
                 box_faces(x0 + 0.01, y - 0.009, LZ[d["level"]] + 0.015,
                           x1 - 0.01, y + 0.009, LZ[d["level"]] + d["height"] - 0.015),
                 "fixture", room="dirty-kitchen", label="ASSUMED telescopic sliding leaf stowed in pocket", kind="door-leaf",
                 element_ids=[door_model_ids[sp["doors"].index(d)]])
        mesh("detail-pocket-track", "black-metal", box_faces(x0, d["y"] - 0.055,
             LZ[d["level"]] + d["height"], d["x"] + d["width"] / 2, d["y"] + 0.055,
             LZ[d["level"]] + d["height"] + 0.024), "fixture", room="dirty-kitchen",
             label="ASSUMED overhead telescopic pocket track", kind="door-track",
             element_ids=[door_model_ids[sp["doors"].index(d)]])
    notes.append("ASSUMED hatch reveals and roll-up shutter housing: shutter raised for all current day views; "
                 "three 0.4 m sliding panels are stowed inside the 0.4 m west pocket, with an overhead track.")

    # Client 2026-11-24 (reference image23): a backsplash slab in the kitchen's own worktop stone, SPLASH (600 mm, the design's K-SPLASH
    # figure) above each base run's worktop, 12 mm thick, on the wall the run stands against. The design model holds no splash zone, so
    # this is a render finish layer hosted on the run (element ids = the run), not a model element: reported, not invented.
    for run_id in ("k-run", "dk-run"):
        run = it_all[run_id]
        ax, ay, _ = FD.to_world_point(run, -run["w"] / 2, -run["d"] / 2, 0, 0)
        bx, by, _ = FD.to_world_point(run, run["w"] / 2, -run["d"] / 2 + SPLASH_T, 0, 0)
        zt = LZ[run["level"]] + run["h"]
        mesh("detail-backsplash-" + run_id, "marble-backsplash",
             box_faces(min(ax, bx), min(ay, by), zt, max(ax, bx), max(ay, by), zt + F3.SPLASH),
             "fixture", room=run["room"], label="client 2026-11-24 backsplash slab, %.0f mm, on the wall behind %s" % (F3.SPLASH * 1000, run_id),
             kind="finish-layer", element_ids=["furn-" + run_id])
    # Client 2026-11-24 (reference image12): the light-marble feature panel on the ensuite wall behind the bath, from the bath rim to
    # 2.40 m, framed by the PCOVE cove (villa_lighting.BATH_PANEL carries the numbers both share).
    bp, ens = VL.BATH_PANEL, F.clear_rect(lay, "parents-ensuite")
    bath = it_all["pe-bath"]
    assert abs(bp["z0"] - bath["h"]) < 1e-9, "the panel starts at the bath rim"
    bb = F.footprint(bath)
    pcx, lz = (bb[0] + bb[2]) / 2, LZ[bath["level"]]
    mesh("detail-bath-feature-panel", "marble-bath-panel",
         box_faces(pcx - bp["width"] / 2, ens[1], lz + bp["z0"], pcx + bp["width"] / 2,
                   ens[1] + bp["wall_finish"] + bp["thick"], lz + bp["z1"]),     # from the shell wall: it replaces the 23 mm marble layer there
         "shell", room="parents-ensuite", label="client 2026-11-24 light-marble feature panel behind the bath, %.0f mm slab on the wall (%.0f mm with its bed)" % (bp["thick"] * 1000, (bp["thick"] + bp["wall_finish"]) * 1000),
         kind="finish-layer", element_ids=["furn-pe-bath"])

    for fitting in sp["bath_fittings"]:
        fid = "detail-" + fitting["id"]
        if fitting["kind"] == "ceiling-rain-head":
            x, y, z = fitting["x"], fitting["y"], LZ[fitting["level"]] + fitting["z"]
            ceiling = VL.ceiling_z(fitting["level"], x=x, y=y, room=fitting["room"], lay=lay, spec=sp)
            mesh(fid + "-drop", "brass", round_tube((x, y, z + .012), (x, y, ceiling), .012),
                 "fixture", room=fitting["room"], label="ASSUMED closed brass ceiling drop, 24 mm diameter", kind="rain-head")
            mesh(fid + "-plate", "brass", round_tube((x, y, z - .014), (x, y, z + .014), .14, 32),
                 "fixture", room=fitting["room"],
                 label="ASSUMED 280 mm diameter thin brass rain head; product pending", kind="rain-head")
            mesh(fid + "-nozzle-face", "black-metal", round_tube((x, y, z - .016), (x, y, z - .014), .125, 32),
                 "fixture", room=fitting["room"], label="ASSUMED recessed nozzle face", kind="rain-head")
            nozzles = []
            for radius, count in ((.045, 8), (.085, 12), (.115, 16)):
                for k in range(count):
                    nx, ny = x + radius*math.cos(2*math.pi*k/count), y + radius*math.sin(2*math.pi*k/count)
                    nozzles.extend(round_tube((nx, ny, z - .019), (nx, ny, z - .016), .002, 8))
            mesh(fid + "-nozzles", "brass", nozzles, "fixture", room=fitting["room"],
                 label="ASSUMED circular nozzle array", kind="rain-head")
        elif fitting["kind"] == "hand-shower":
            x, y, z = fitting["x"], fitting["y"], LZ[fitting["level"]] + fitting["z"]
            rail_y = y + .025
            walls = F._walls(sp, fitting["level"])
            wall = min(walls, key=lambda w: math.hypot(max(w[0]-x, 0, x-w[2]),
                                                       max(w[1]-rail_y, 0, rail_y-w[3])))
            if x < wall[0]:
                mount = (wall[0] + .02, rail_y)
            elif x > wall[2]:
                mount = (wall[2] - .02, rail_y)
            elif rail_y > wall[3]:
                mount = (x, wall[3] - .02)
            else:
                mount = (x, wall[1] + .02)
                if fitting["room"] == "parents-ensuite" and abs(x - pcx) <= bp["width"] / 2 and lz + bp["z0"] <= z <= lz + bp["z1"]:
                    # the riser rail now stands on the feature panel's face, not on the bare wall layer behind it (a bracket that ended
                    # inside the panel read as an unsupported fitting in the mounting solver, 2026-11-24)
                    mount = (x, ens[1] + bp["wall_finish"] + bp["thick"])
            mesh(fid + "-rail", "brass", round_tube((x, rail_y, z - .35), (x, rail_y, z + .45), .012),
                 "fixture", room=fitting["room"], label="ASSUMED 800 mm closed brass riser rail", kind="riser-rail")
            for suffix, zz in (("lower", z - .31), ("upper", z + .41)):
                mesh(fid + "-bracket-" + suffix, "brass", round_tube((x, rail_y, zz),
                     (mount[0], mount[1], zz), .018), "fixture", room=fitting["room"],
                     label="ASSUMED rail wall bracket", kind="rail-bracket")
            mesh(fid + "-slider", "brass", round_tube((x, rail_y, z + .22),
                 (x, rail_y, z + .29), .022), "fixture", room=fitting["room"],
                 label="ASSUMED adjustable hand shower slider", kind="riser-rail")
            mesh(fid + "-head", "brass", round_tube((x, rail_y + .035, z + .14),
                 (x, rail_y + .07, z + .31), .013) +
                 round_tube((x, rail_y + .07, z + .31), (x, rail_y + .095, z + .34), .038),
                 "fixture", room=fitting["room"], label="ASSUMED shaped brass handset with outlet", kind="shower-head")
            hose_points = [(x, rail_y + .035, z + .14), (x + .06, rail_y + .10, z - .02),
                           (x + .09, rail_y + .12, z - .28), (x + .02, rail_y + .055, z - .34),
                           (x, y, z - .24)]
            hose = []
            for a, b in zip(hose_points, hose_points[1:]):
                hose.extend(round_tube(a, b, .006, 12))
            mesh(fid + "-hose", "brass", hose, "fixture", room=fitting["room"],
                 label="ASSUMED curved brass shower hose", kind="shower-hose")
        elif fitting["kind"] == "linear-drain":
            x0, x1, y0, y1 = (fitting[k] for k in ("x0", "x1", "y0", "y1"))
            top = LZ[fitting["level"]] + .0015
            recess = box_faces(x0, y0, top - .009, x1, y1, top - .006)
            recess += box_faces(x0, y0, top - .006, x0 + .002, y1, top - .001)
            recess += box_faces(x1 - .002, y0, top - .006, x1, y1, top - .001)
            mesh(fid + "-recess", "black-metal", recess,
                 "fixture", room=fitting["room"], label="ASSUMED dark drain channel recess", kind="drain")
            steel = []
            for xa, xb in ((x0, x0 + .003), (x1 - .003, x1)):
                steel.extend(box_faces(xa, y0, top - .006, xb, y1, top))
            for yy in (y0, y1 - .003):
                steel.extend(box_faces(x0, yy, top - .006, x1, yy + .003, top))
            for k in range(18):
                yy = y0 + .012 + k*(y1-y0-.024)/18
                steel.extend(box_faces(x0 + .004, yy, top - .002, x1 - .004, yy + .003, top))
            mesh(fid, "stainless", steel, "fixture", room=fitting["room"],
                 label="ASSUMED flush slotted stainless linear drain; floor fall not modelled", kind="drain")
        else:
            # WP4-B4 (client: "the glass looked too reflective"): a dedicated material carrying THIS fitting's own
            # measured transmittance (0.91) and index of refraction (1.52) from revit_spec's bath_fittings --
            # 10 mm low-iron glass, not the generic "glass-guard" (stair-guard assumption, no ior field) reused
            # here before. roughness=0: real low-iron glass, not a frosted or textured screen.
            mname = "glass-bath-screen"
            # Round-3 defect 4 (v12-ensuite.png): the lead's diagnosis, confirmed here -- this was a
            # ZERO-THICKNESS plane with a refractive glass shader (interfaces=1). A ray entering the front face
            # of a plane with no back face has nowhere to exit, so Cycles' glass BSDF total-internally-reflects
            # it back toward the camera: it reads as a mirror, not as glass. Fix: a real 10 mm closed pane
            # (box_faces, both faces + the four edges) and interfaces=2, matching the fitting's OWN measured
            # transmittance (0.91 total, both interfaces) and IOR (1.52) from revit_spec's bath_fittings.
            GLASS_T = 0.01
            fill_defaults(mats, {mname: dict(kind="glass", base_rgb=[1, 1, 1], transmittance=fitting["transmittance"],
                               ior=fitting["ior"], roughness=0.0, interfaces=2,
                               note="fixed frameless bath screen, 10 mm closed pane, %s (%s)"
                                    % (fitting["id"], fitting["optical_note"]))})
            mesh(fid, mname, box_faces(fitting["x0"], fitting["y"] - GLASS_T / 2, fitting["sill"],
                 fitting["x1"], fitting["y"] + GLASS_T / 2, fitting["head"]), "fixture", room=fitting["room"],
                 label="ASSUMED fixed frameless bath screen, 10 mm closed pane, open entry at far end", kind="glass-pane")
    for vent in sp["ventilation"]:
        x, y, z = vent["fan"]
        z += LZ[vent["level"]]
        end_y = vent["duct_route"][-1][1]
        # The Revit service route remains authored; the exposed box was a render proxy.
        # Its concealed ceiling-void routing and penetration have no coordinated section yet.
        ceiling = VL.ceiling_z(vent["level"], x=x, y=y, room=vent["room"], lay=lay, spec=sp)
        mesh("detail-vent-" + vent["room"] + "-valve", "paint-white-satin",
             round_tube((x, y, ceiling - .012), (x, y, ceiling - .003), .065, 24),
             "fixture", room=vent["room"],
             label="ASSUMED 130 mm white round ceiling extract valve; concealed service duct", kind="extract-valve")
        # Four perimeter members and spaced blades leave actual visible slots into the duct.
        facade_faces = [w[3] for w in F._walls(sp, vent["level"])
                        if w[0] <= x <= w[2] and w[3] <= end_y]
        facade_y = max(facade_faces)  # the service route continues 100 mm beyond this built exterior face
        face_y = facade_y - .012
        grille = []
        for xa, xb in ((x - .12, x - .105), (x + .105, x + .12)):
            grille.extend(box_faces(xa, face_y, z - .12, xb, face_y + .012, z + .12))
        for za, zb in ((z - .12, z - .105), (z + .105, z + .12)):
            grille.extend(box_faces(x - .105, face_y, za, x + .105, face_y + .012, zb))
        for k in range(7):
            zz = z - .09 + k*.03
            grille.extend(box_faces(x - .107, face_y, zz, x + .107, face_y + .009, zz + .009))
        mesh("detail-vent-" + vent["room"] + "-grille", "alu-bronze", grille,
             "fixture", room=vent["room"],
             label="ASSUMED 240 mm square louvred external extract grille with open slots: " + vent["room"], kind="fan-grille")
    notes.append("ASSUMED bath-fitting bodies and fixing details follow the specified rain heads, hand shower rails, "
                 "guest bathroom 70 mm flush linear drain and ensuite fixed frameless screen. Guest bathroom and dirty-kitchen ducts remain in the Revit services specification but are omitted from the visible render pending ceiling-void coordination; round ceiling valves and external grilles are shown. "
                 "the dirty-kitchen cooker hood is the specified extract source. Drip, flow and products remain "
                 "service selections, not render claims.")

    # ---- construction details (labelled): skirting on internal wall faces (cut at doors), frames on glazing,
    # architraves and handles on internal doors
    from . import revit_spec as RS2
    for lv in ("B", "GF"):
        zf = LZ[lv] + 0.002
        faces, skirt_ranges = [], []
        for (x0, y0, x1, y1) in F._walls(sp, lv):
            horiz = (x1 - x0) >= (y1 - y0)
            for side in (-1, 1):
                skirt_start = len(faces)
                if horiz:
                    yy = y0 if side < 0 else y1
                    probe = _room_at(lay, (x0 + x1) / 2, yy + side * 0.1, zf + 0.5)
                    if probe in FINISH and FINISH[probe][1] == "plaster-warm-white":
                        a_, b_ = (yy - 0.012, yy) if side < 0 else (yy, yy + 0.012)
                        faces += box_faces(x0, a_, zf, x1, b_, zf + 0.08)
                else:
                    xx = x0 if side < 0 else x1
                    probe = _room_at(lay, xx + side * 0.1, (y0 + y1) / 2, zf + 0.5)
                    if probe in FINISH and FINISH[probe][1] == "plaster-warm-white":
                        a_, b_ = (xx - 0.012, xx) if side < 0 else (xx, xx + 0.012)
                        faces += box_faces(a_, y0, zf, b_, y1, zf + 0.08)
                skirt_ranges.append((skirt_start, len(faces), probe and "room-" + probe))
        mesh("detail-skirting-" + lv, "paint-white-satin", faces, "shell", label="detail: 80 mm painted skirting", kind="finish-layer",
             **EID.declare(skirt_ranges))
    frames, frame_ranges = [], []
    for m in [m for m in meshes if m["material"] == "glass-clear"]:
        for face in m["faces"][::6]:
            frame_start = len(frames)
            xs_ = [q[0] for q in face]
            ys_ = [q[1] for q in face]
            zs_ = [q[2] for q in face]
            fw = 0.05
            if max(xs_) - min(xs_) < 1e-3:                    # a pane in a y-z plane
                x_ = xs_[0]
                ya, yb, za, zb = min(ys_), max(ys_), min(zs_), max(zs_)
                for bx in ((ya, ya + fw, za, zb), (yb - fw, yb, za, zb), (ya, yb, za, za + fw), (ya, yb, zb - fw, zb)):
                    frames += box_faces(x_ - 0.03, bx[0], bx[2], x_ + 0.03, bx[1], bx[3])
                if yb - ya > 1.6:                                 # sliding panels meet at a mullion
                    mid = (ya + yb) / 2
                    frames += box_faces(x_ - 0.03, mid - fw / 2, za, x_ + 0.03, mid + fw / 2, zb)
            elif max(ys_) - min(ys_) < 1e-3:
                y_ = ys_[0]
                xa, xb, za, zb = min(xs_), max(xs_), min(zs_), max(zs_)
                for bx in ((xa, xa + fw, za, zb), (xb - fw, xb, za, zb), (xa, xb, za, za + fw), (xa, xb, zb - fw, zb)):
                    frames += box_faces(bx[0], y_ - 0.03, bx[2], bx[1], y_ + 0.03, bx[3])
                if xb - xa > 1.6:
                    mid = (xa + xb) / 2
                    frames += box_faces(mid - fw / 2, y_ - 0.03, za, mid + fw / 2, y_ + 0.03, zb)
            frame_ranges.append((frame_start, len(frames), id_registry.lookup(face)))
    mesh("detail-window-frames", "alu-bronze", frames, "shell", label="detail: 50 mm aluminium frames (ASSUMED)", kind="window-frame",
         **EID.declare(frame_ranges))
    arch, handles, arch_ranges, handle_ranges = [], [], [], []
    for door_index, d in enumerate(sp["doors"]):
        if d.get("garden") or d.get("sliding"):
            continue
        arch_start, handle_start = len(arch), len(handles)
        z0 = LZ[d["level"]] + 0.002
        h_ = d.get("height", 2.1)
        w_ = d["width"]
        axis = F._door_axis(d)
        for s_ in (-1, 1):
            if axis == "h":
                yy = d["y"] + s_ * 0.06
                for bx in ((d["x"] - w_ / 2 - 0.07, d["x"] - w_ / 2), (d["x"] + w_ / 2, d["x"] + w_ / 2 + 0.07)):
                    arch += box_faces(bx[0], min(yy, yy + s_ * 0.015), z0, bx[1], max(yy, yy + s_ * 0.015), z0 + h_ + 0.07)
                arch += box_faces(d["x"] - w_ / 2 - 0.07, min(yy, yy + s_ * 0.015), z0 + h_, d["x"] + w_ / 2 + 0.07,
                                  max(yy, yy + s_ * 0.015), z0 + h_ + 0.07)
                hx = d["x"] + w_ / 2 - 0.08
                handles += box_faces(hx - 0.07, min(d["y"], d["y"] + s_ * 0.07), z0 + 1.02, hx + 0.03,
                                     max(d["y"], d["y"] + s_ * 0.07), z0 + 1.04)
            else:
                xx = d["x"] + s_ * 0.06
                for by_ in ((d["y"] - w_ / 2 - 0.07, d["y"] - w_ / 2), (d["y"] + w_ / 2, d["y"] + w_ / 2 + 0.07)):
                    arch += box_faces(min(xx, xx + s_ * 0.015), by_[0], z0, max(xx, xx + s_ * 0.015), by_[1], z0 + h_ + 0.07)
                arch += box_faces(min(xx, xx + s_ * 0.015), d["y"] - w_ / 2 - 0.07, z0 + h_, max(xx, xx + s_ * 0.015),
                                  d["y"] + w_ / 2 + 0.07, z0 + h_ + 0.07)
                hy = d["y"] + w_ / 2 - 0.08
                handles += box_faces(min(d["x"], d["x"] + s_ * 0.07), hy - 0.07, z0 + 1.02, max(d["x"], d["x"] + s_ * 0.07),
                                     hy + 0.03, z0 + 1.04)
        arch_ranges.append((arch_start, len(arch), door_model_ids[door_index]))
        handle_ranges.append((handle_start, len(handles), door_model_ids[door_index]))
    mesh("detail-architraves", "paint-white-satin", arch, "shell", label="detail: 70 mm architraves", kind="door-trim",
         **EID.declare(arch_ranges))
    mesh("detail-door-handles", "brass", handles, "fixture", label="detail: lever handles", kind="door-handle",
         **EID.declare(handle_ranges))
    notes.append("Construction details added for the render: 80 mm skirting, 50 mm aluminium window frames and "
                 "mullions, 70 mm architraves and lever handles (not yet in the Revit model).")

    # ---- curtains (client 2026-09-28): sheer + a heavy layer on a ceiling track, whole villa. RULE: every window
    # and glazed garden door in a room whose occupancy is "bedroom", "living", "dining" or "study" gets curtains;
    # kitchens/dirty kitchen (occupancy "kitchen"/"utility"), bathrooms/WC (occupancy "wc"/"bathroom"/"ensuite") and
    # the stair void (no glazing) get none -- the client's "bedrooms + living spaces". Bedrooms get a blackout heavy
    # layer, living/dining/study a dim-out one (curtain-heavy / curtain-heavy-dimout, above). Geometry is built and
    # cloth-simulated in villa_scene.build_curtains (photoreal._grid/_simulate, the tested bedroom curtain ported
    # and made axis-general); this list is the authored contract it consumes and, like the cloth duvets, is NOT a
    # static mesh -- the float/passage guards never see it, so a dedicated test below checks the open state
    # directly against render_support.blocked_openings.
    curtains = []
    curtain_openings = ([dict(w, kind="window") for w in sp["windows"]] +
                        [dict(d, kind="garden-door") for d in sp["doors"] if d.get("garden")])
    curtain_counts = {}
    for o in curtain_openings:
        room = o["room"] if o["kind"] == "window" else next(r for r in o["rooms"] if r != "yard")
        occ = lay["rooms"][room]["occupancy"]
        if occ not in CURTAIN_OCC:
            continue
        axis = (o.get("span") or [None])[0]
        if axis not in ("h", "v"):
            continue
        rx0, ry0, rx1, ry1 = F.clear_rect(lay, room)
        rcx, rcy = (rx0 + rx1) / 2, (ry0 + ry1) / 2
        sign = 1 if (rcy > o["y"] if axis == "h" else rcx > o["x"]) else -1
        # Lead review (draft render 1): the old track/panels were offset a few cm from the WINDOW LINE (o["x"]/
        # o["y"]), which sits inside the wall's own thickness -- still behind detail-window-frames (alu-bronze,
        # +-30 mm of that same line) and inside the reveal, so the closed curtain read as hanging inside the
        # window, split by the mullion. A ceiling-track curtain hangs on the ROOM side of the WALL, not the
        # glazing: `wall_face` is clear_rect's boundary on this side (the room's own clear-floor edge, already
        # inset past the wall's full thickness -- 0.20 m envelope / 0.05 m partition, F.clear_rect's own numbers,
        # not re-derived here), and villa_scene.build_curtains hangs the sheer 0.10 m and the heavy 0.15 m beyond
        # THAT face into the room.
        wall_face = (ry1 if sign < 0 else ry0) if axis == "h" else (rx1 if sign < 0 else rx0)
        level, width = o["level"], o["width"]
        floor_z = LZ[level]
        track_z = VL.ceiling_z(level, x=o["x"], room=room, y=o["y"], lay=lay, spec=sp)
        curtain_counts[room] = curtain_counts.get(room, 0) + 1
        cid = "curtain-%s-%02d" % (room, curtain_counts[room])
        bedroom = occ == "bedroom"
        # Lead review (draft render 2): a 0.14 m flat cap was a curtain that could not physically exist -- a pair
        # of panels for a 2.4-2.76 m door carries roughly double fullness (~5 m of fabric) and cannot gather into
        # 0.14 m. STACK_RATIO (0.18 x opening width, per side, sheer and heavy stacking together) is the ASSUMED
        # typical stacking allowance for pleated drapery -- not a cited standard, there isn't one for this. The
        # stack sits beyond the opening as far as the wall PIER allows (`pier_reach`, capped by revit_spec.REVEAL
        # so it never runs past the kept wall into the next opening or a corner); whatever more the ratio calls
        # for hangs in front of the glazing/frame instead (a real short-pier install: the stack partly overlaps
        # the glass edge). For a DOOR (garden/glazed; a window is never walked through, so it carries no passage
        # rule) that overlap is capped so the two stacks together still leave F.BODY (0.914 m, "card
        # mitton-path-of-travel-min: paths of travel at least 36 in") clear through the opening -- centred, since
        # none of this villa's garden-door spec entries mark an operable side.
        STACK_RATIO = 0.18
        pier_reach = round(min(0.18, RS.REVEAL - 0.02), 3)
        desired_stack = round(STACK_RATIO * width, 3)
        opening_kind = o["kind"]
        clear_width = None
        if opening_kind == "garden-door":
            max_overlap_each = max(0.0, (width - F.BODY) / 2)
            overlap = min(max(0.0, desired_stack - pier_reach), max_overlap_each)
            clear_width = round(width - 2 * overlap, 3)
        else:
            overlap = max(0.0, desired_stack - pier_reach)
        stack = round(pier_reach + overlap, 3)
        # Client FINAL 2026-11-26 (R3): the bed head stands under this window (pillows 0.07 m off the glass), so a draw curtain would cut
        # through them. The window gets a ROLLER BLACKOUT in the reveal and FIXED side drapes: the heavy leaves stay stacked on the piers
        # (no glazing overlap), the sheer and the closed heavy layer are not built for it.
        fixed_drapes = room == "parents-bed" and axis == "h" and o["y"] > rcy
        if fixed_drapes:
            stack = pier_reach
        park, park_from = CURTAIN_PARK.get(cid, (None, None))
        if park:
            assert axis == "h" and park == "r", cid                 # only the east draw of an x-running window is built
            # the stacks end 0.02 m short of the room's east face; both leaves (sheer and heavy) draw there, side by side,
            # each gathered into half the room left between park_from and that face (a fuller stack than the ASSUMED
            # 0.18 x width is not asked for: this one is the same fabric gathered tighter, 0.34 m a leaf)
            park_reach = round(rx1 - 0.02 - (o["x"] + width / 2), 3)
            stack = round(min(stack, (rx1 - 0.02 - park_from) / 2), 3)
        curtains.append(dict(
            id=cid, room=room, level=level, axis=axis, center=[o["x"], o["y"]], width=round(width, 3),
            floor_z=floor_z, track_z=round(track_z, 3), normal_sign=sign, wall_face=round(wall_face, 3),
            bedroom=bedroom, opening_kind=opening_kind,
            sheer_material="curtain-sheer", heavy_material="curtain-heavy" if bedroom else "curtain-heavy-dimout",
            open_stack_m=stack, open_pier_reach_m=pier_reach, closed_overlap_m=0.05,
            sheer_half_inner_m=sheer_half_inner(width, opening_kind),
            **({"open_clear_width_m": clear_width} if clear_width is not None else {}),
            **({"park_side": park, "park_reach_m": park_reach} if park else {}),
            **({"fixed_drapes": True} if fixed_drapes else {}),
            # Floor-length regardless of sill height: a punched bedroom window's curtain still runs track-to-floor
            # (the norm in bedrooms/living rooms, not a curtain cut to the glass), so track_z/floor_z alone (not
            # the window's own sill/head) drive villa_scene.build_curtains' panel height.
            label="ASSUMED curtains: sheer + %s, ceiling track, floor-length" % ("blackout" if bedroom else "dim-out")))
        # The track: a slim ceiling-fixed rail spanning width + pier_reach m each side, centred 0.125 m beyond the
        # wall's inner face (mid-way through the sheer/heavy hanging band villa_scene uses) -- clear of the frame
        # and reveal, not offset from the glazing line. It already runs the full opening width, so no change is
        # needed for a stack that overlaps the glazing (that is fabric on the SAME rail, gathered further in).
        half = width / 2 + pier_reach
        half_lo = half
        if park:
            half, half_lo = width / 2 + park_reach, width / 2 + 0.05
        z0, z1 = track_z - 0.03, track_z
        track_at = wall_face + sign * 0.125
        d0, d1 = sorted((track_at - 0.02, track_at + 0.02))
        if axis == "h":
            box = (o["x"] - half_lo, d0, z0, o["x"] + half, d1, z1)
        else:
            box = (d0, o["y"] - half_lo, z0, d1, o["y"] + half, z1)
        mesh("detail-" + cid + "-track", "black-metal", box_faces(*box), "fixture", room=room,
             label="detail: curtain ceiling track (ASSUMED)", kind="curtain-track")
        if fixed_drapes:
            # Roller blackout in the reveal (ASSUMED product-neutral): a 60 x 60 mm cassette at the window head, tucked inside the reveal
            # (room side of the 50 mm frame), the fabric 4 mm thick from the cassette down to the sill when lowered (hidden by day).
            gl = o["width"] / 2 - 0.02
            yface = wall_face                                    # the room-side face of the wall (clear_rect)
            sgn = sign
            ya, yb = sorted((yface - sgn * 0.02, yface - sgn * 0.08))
            zhead = LZ[level] + o["sill"] + o["height"]
            mesh("detail-roller-" + cid + "-cassette", "black-metal",
                 box_faces(o["x"] - gl, ya, zhead - 0.07, o["x"] + gl, yb, zhead - 0.01), "fixture", room=room,
                 label="detail: roller blackout cassette in the reveal (ASSUMED)", kind="roller-blind")
            yc0, yc1 = sorted((yface - sgn * 0.03, yface - sgn * 0.034))
            mesh("detail-roller-" + cid + "-fabric", "curtain-heavy",
                 box_faces(o["x"] - gl + 0.01, yc0, LZ[level] + o["sill"] + 0.01, o["x"] + gl - 0.01, yc1, zhead - 0.07), "fixture",
                 room=room, label="detail: roller blackout fabric, lowered (night views only)", kind="roller-blind")
    # WP4-B1: the daybed item now carries curtain=False (villa_furnish.py ~199) -- the nook curtain and its ceiling
    # track are REMOVED, not just hidden, per the design-layer review. No "curtain-library-nook" curtain and no
    # "detail-curtain-library-nook-track" mesh are emitted any more (see test_render_standard's negative assertion).
    assert it_all["library-daybed"].get("curtain") is False
    notes.append("Curtains (client 2026-09-28): sheer linen (rough_linen, transmittance 0.55) + a heavy layer on a "
                 "ceiling track, every bedroom and living-space window and glazed garden door -- blackout "
                 "(transmittance 0.02) in bedrooms, dim-out (0.10) in living/dining/study. Kitchens, the dirty "
                 "kitchen, bathrooms/WC and the stair void have none. By day each side stacks to 0.18 x the "
                 "opening's width (ASSUMED typical stacking allowance for pleated drapery, not a cited standard): "
                 "as far beyond the opening as the wall pier allows, the rest overlapping the glazing edge, as a "
                 "short-pier install does -- for a garden/glazed door this is capped so the two stacks still leave "
                 "0.914 m clear to walk through (F.BODY, card mitton-path-of-travel-min); a window carries no such "
                 "cap. The heavy layer closes across the opening at night; the sheer layer stays open in both "
                 "states (its job is daytime diffusion, and the closed heavy layer already gives the night "
                 "blackout/dim-out). ASSUMED: track and stacking dimensions, not a specified product.")
    for v in views:
        # the parents' east tray: closed in every view, pulled out (copy shown, closed one hidden) in the n18 close view only
        tray_hide = tray_closed if v["id"] == TRAY_VIEW else [m["id"] for m in meshes if m["id"].startswith(TRAY_OPEN_PREFIX)]
        if tray_hide:
            fill_defaults(v, {"hide_meshes": []})
            override(v, "hide_meshes", v["hide_meshes"] + tray_hide, "the east tray is closed or pulled out per view")
    for v in views:
        if v["state"] in DAY_CURTAIN_STATE_STATES and curtains:
            fill_defaults(v, {"curtain_state": SHEER_HALF_STATE})
        if v["state"] == "exterior-dusk":
            continue
        hidden = curtain_hidden_meshes(curtains, v['state'])
        if hidden:
            if "hide_meshes" in v:
                override(v, "hide_meshes", v["hide_meshes"] + hidden,
                         "hide curtain leaves that are open in this view state")
            else:
                fill_defaults(v, {"hide_meshes": hidden})

    from . import villa_landscape as LAND
    from .garden_sun import SunStudy, active_study, DATES, audit_plants
    from ..orientation import record as orientation_record
    sun_study = SunStudy(dict(meshes=meshes, materials=mats))
    if GARDEN_SOURCE == "ldb":
        land_meshes, land_props, land_notes, land_plan = garden_ldb(mats, views, meshes)
    else:
        sun_token = active_study.set(sun_study)
        try:
            land_meshes, land_props, land_notes, land_plan = LAND.build(sp, lay)
        finally:
            active_study.reset(sun_token)
        LAND.reveal_ground_soil(meshes,land_meshes)
    meshes.extend(land_meshes)
    notes.extend(land_notes)

    # ---- lights and fixture bodies
    lights = []
    if GARDEN_SOURCE == "ldb":      # lane LG: the garden's own lighting design (lightcalc.garden), built by landscape/build/lights.py
        from ..landscape.build import production as PRD_LG
        lights.extend(PRD_LG.lights())
    walls_by_level = {lv: F._walls(RS.build(lay), lv) for lv in ("B", "GF")}
    for f in VL.design(lay):
        record = f.record
        k = record.definition.spec
        housing = record.housing
        prod = dict(record.product) or None
        cct = record.cct_k
        pinfo = ({"manufacturer": prod["manufacturer"], "code": prod["code"], "generic": False,
                  "substitute": prod["substitute"]} if prod else {"manufacturer": "generic", "code": f.kind,
                                                                  "generic": True})
        if record.mount == "recessed":
            ies = record.ies_relative
            lights.append(dict(id=f.id, room=f.room, layer=f.layer, type="ies", position=list(record.render_position),
                               aim=_unit(f.aim), spin_deg=0.0, ies=ies, lumens=round(record.flux_lm, 1), cct_k=cct, cri=k["cri"],
                               product=pinfo, dimmer=1.0))
            mesh("fix-" + f.id, "black-metal", disc_down(f.x, f.y, f.z + housing["trim_z"], housing["trim_radius"]), "fixture", room=f.room,
                 label="fitting " + f.id, kind="downlight-trim")
            mats.setdefault("lens-%d" % cct, dict(kind="emissive", base_rgb=[1, 1, 1], emission_lm_per_m2=40000.0,
                                                  cct_k=cct, note="visible lens glow (no light contribution)"))
            mesh("lens-" + f.id, "lens-%d" % cct, disc_down(f.x, f.y, f.z + housing["lens_z"], housing["lens_radius"]), "fixture",
                 room=f.room, label="fitting " + f.id,
                 visibility={"camera": True, "glossy": True, "diffuse": False, "shadow": False,
                             "transmission": False}, layer=f.layer, kind="light-lens")
        elif f.kind == "DESK":
            lights.append(dict(id=f.id, room=f.room, layer=f.layer, type="ies", position=list(record.render_position),
                               aim=[0.0, 0.0, -1.0], spin_deg=0.0, ies=record.ies_relative, lumens=round(record.flux_lm, 1),
                               cct_k=cct, cri=k["cri"], product=pinfo, dimmer=1.0))
            # a TABLE lamp on the desk it serves: weighted base on the desktop, a stem, the open shade (a hood over
            # the lamp, open below). The first version bracketed an arm to the nearest wall in y; over the kids'
            # desks that wall is the window, so the shades hung in the glass (client: "flying" objects).
            from .. import furniture as G_
            desk = next((i for i in F.layout(lay) if i["type"] == "desk" and i["level"] == f.level and
                         F.footprint(i)[0] <= f.x <= F.footprint(i)[2] and F.footprint(i)[1] <= f.y <= F.footprint(i)[3]),
                        None)
            if desk is None:
                raise ValueError(f.id + ": a desk lamp must stand on a desk")
            ztop = LZ[desk["level"]] + desk["h"]

            def cyl(cx_, cy_, r, z0, z1, seg=20):
                vv, tt = G_._cylinder(cx_, cy_, z0, z1, r, seg)
                return [[list(vv[i]) for i in t] for t in tt]
            # an arm lamp: the weighted base at the BACK of the desk, the stem, then an arm over the task point.
            # Draft 10's base stood ON the task point and shaded it (kids' desks measured 1 lx of 400).
            bx, by = {0: (0, -1), 180: (0, 1), -90: (-1, 0), 90: (1, 0)}[desk["rot"]]
            q_ = F.footprint(desk)
            reach = housing["reach"]
            base_x = min(max(f.x + bx * reach, q_[0] + 0.09), q_[2] - 0.09)
            base_y = min(max(f.y + by * reach, q_[1] + 0.09), q_[3] - 0.09)
            top = f.z + housing["arm_top"]
            arm = box_faces(min(base_x, f.x) - housing["stem_radius"], min(base_y, f.y) - housing["stem_radius"], top - housing["stem_radius"],
                            max(base_x, f.x) + housing["stem_radius"], max(base_y, f.y) + housing["stem_radius"], top + housing["stem_radius"])
            mesh("lamp-shade-" + f.id, "black-metal",
                 box_faces(f.x - housing["shade_half"], f.y - housing["shade_half"], f.z + housing["shade_bottom"], f.x + housing["shade_half"], f.y + housing["shade_half"], f.z + housing["shade_top"])
                 + cyl(f.x, f.y, housing["stem_radius"], f.z + housing["shade_top"], top), "fixture", room=f.room, label="fitting " + f.id, kind="lamp-head")
            mesh("lamp-arm-" + f.id, "black-metal",
                 cyl(base_x, base_y, housing["base_radius"], ztop, ztop + housing["base_height"]) + cyl(base_x, base_y, housing["stem_radius"], ztop + housing["base_height"], top + housing["stem_radius"])
                 + arm, "fixture", room=f.room, label="fitting " + f.id + " (base, stem and arm)", kind="lamp-arm")
        elif f.kind == "VSCONCE":
            area = housing["emitting_area"]
            mname = "opal-vsconce-%d" % cct
            mats[mname] = dict(kind="emissive", base_rgb=[0.95, 0.93, 0.90],
                               emission_lm_per_m2=round(record.flux_lm / area, 1), cct_k=cct,
                               note="vertical opal sconce, %d lm (GENERIC)" % f.lumens)
            mesh("lamp-" + f.id, mname, box_faces(f.x - housing["half_width"], f.y - housing["half_width"], f.z - housing["half_height"], f.x + housing["half_width"], f.y + housing["half_width"],
                                                  f.z + housing["half_height"]), "fixture", room=f.room, label="fitting " + f.id,
                 layer=f.layer, kind="light-diffuser")
            # its wall bracket: the design sets the tube 60 mm off the wall (to its axis); the first version left a
            # 30 mm air gap behind it
            ax_ = 1 if f.aim[0] > 0 else -1
            wall_x = f.x - ax_ * housing["wall_offset"]
            mesh("bracket-" + f.id, "brass", box_faces(min(wall_x, f.x - ax_ * housing["half_width"]), f.y - housing["bracket_half_width"], f.z - housing["bracket_half_height"],
                                                       max(wall_x, f.x - ax_ * housing["half_width"]), f.y + housing["bracket_half_width"], f.z + housing["bracket_half_height"]),
                 "fixture", room=f.room, label="fitting " + f.id + " (bracket)", kind="rail-bracket")
        elif f.kind == "SWING":
            # Client round-3 (v02/v24, library nook): the previous swing lamp was three flat brass BOXES --
            # no round plate, no articulated joint, no shade -- and read as "tiny brass boxes", not a
            # recognisable fitting. Rebuilt as a round wall plate, two knuckle-jointed 0.30 m arm segments
            # (villa_lighting's own SWING spec states "articulated 0.6 m reach" -- exactly 2 x 0.30 m), and a
            # conical shade D120 angled down over the existing emissive disc, in brass (plate, arm) + black
            # (knuckle, shade).
            wall_x, wall_y = f.extra["wall_plate"]
            arm_l = housing["arm_length"]
            span = abs(f.x - wall_x)
            half = span / 2
            kick = math.sqrt(max(arm_l * arm_l - half * half, 0.0))
            if span > 2 * arm_l:
                notes.append("ASSUMED %s: SWING reach %.2f m exceeds two 0.30 m segments (0.60 m); arm shown "
                             "stretched, not to the stated segment length" % (f.id, span))
                kick = 0.0
            base_pt = (wall_x, wall_y, f.z)
            elbow_pt = ((wall_x + f.x) / 2, wall_y + kick, f.z)
            head_pt = (f.x, f.y, f.z)

            def wall_disc(x, r, n=16):
                return [[x, wall_y + r * math.cos(2 * math.pi * k / n),
                         f.z + r * math.sin(2 * math.pi * k / n)]
                        for k in range(n)]
            toward = 1 if f.x > wall_x else -1
            plate_front = wall_disc(wall_x + toward * housing["plate_depth"], housing["plate_radius"])
            plate_back = wall_disc(wall_x, housing["plate_radius"])
            if toward < 0:
                plate_front.reverse()
                plate_back.reverse()
            mesh("swing-plate-" + f.id, "brass", pane_faces(plate_front, plate_back),
                 "fixture", room=f.room, label="SWING round wall plate, D100", kind="wall-plate")
            mesh("swing-arm-" + f.id, "brass", rod_faces(base_pt, elbow_pt, housing["arm_radius"]) + rod_faces(elbow_pt, head_pt, housing["arm_radius"]),
                 "fixture", room=f.room, label="SWING articulated arm, two 0.30 m knuckle-jointed segments", kind="lamp-arm")
            mesh("swing-knuckle-" + f.id, "black-metal", sphere(*elbow_pt, housing["knuckle_radius"]),
                 "fixture", room=f.room, label="SWING knuckle joint", kind="lamp-joint")
            shade_r, shade_h, tilt, seg = housing["shade_radius"], housing["shade_height"], housing["shade_tilt"], 16
            apex = (f.x, f.y - tilt, f.z + shade_h)
            ring = [[f.x + shade_r * math.cos(2 * math.pi * k / seg), f.y + shade_r * math.sin(2 * math.pi * k / seg), f.z]
                    for k in range(seg)]
            # A thin closed shade has outer and inner walls joined around its lip.
            inner_apex = (apex[0], apex[1], apex[2] - housing["shade_inner_drop"])
            inner_ring = [[f.x + (shade_r - housing["shade_wall"]) * math.cos(2 * math.pi * k / seg),
                           f.y + (shade_r - housing["shade_wall"]) * math.sin(2 * math.pi * k / seg), f.z + housing["shade_lip"]]
                          for k in range(seg)]
            shade_faces = ([[apex, ring[(i + 1) % seg], ring[i]] for i in range(seg)] +
                           [[inner_apex, inner_ring[i], inner_ring[(i + 1) % seg]] for i in range(seg)] +
                           [[ring[i], ring[(i + 1) % seg], inner_ring[(i + 1) % seg], inner_ring[i]]
                            for i in range(seg)])
            shade_faces = [face[::-1] for face in shade_faces]
            mesh("swing-head-" + f.id, "black-metal", shade_faces, "fixture", room=f.room,
                 label="SWING conical shade D120, angled down", kind="lamp-head")
            name = "swing-disc-%d" % cct
            mats[name] = dict(kind="emissive", base_rgb=[1, 0.94, 0.82],
                              emission_lm_per_m2=round(record.flux_lm / (math.pi * housing["emitter_radius"]**2), 1), cct_k=cct)
            mesh("swing-emitter-" + f.id, name, disc_down(f.x, f.y, f.z + housing["emitter_z"], housing["emitter_radius"]),
                 "fixture", room=f.room, label="SWING emitting disc", layer=f.layer, kind="light-lens")
        elif f.kind in ("PEN-GLOBE", "PEN-SMALL", "SCONCE", "WALL-READ"):
            r = housing["radius"]
            area = 4 * math.pi * r * r
            mname = "opal-%s-%d" % (f.kind.lower(), cct)
            # Client round-3 (v01-stair-void.png): the island/stair-void globes read as "smoky grey glass". Cause:
            # kind="glass" put a ROUGH (0.35) Principled-BSDF dielectric on the shell -- a rough refractive glass
            # has no bulk scattering, so at most viewing angles it mostly REFLECTS the room (grey) and only shows
            # the interior bulb through narrow refraction cones; it also picked up architectural_glass()'s
            # shadow/diffuse-ray transparent mix (photoreal.py), meant for window panes, not a lamp shade. Fix:
            # "translucent" (already implemented in add_material for the curtains -- a Principled BSDF diffuse
            # mixed with a Translucent BSDF by `transmittance`) is the correct opal-glass model: a soft white
            # diffuse body PLUS diffuse transmission of the inner bulb's light outward, with no hard specular
            # highlight and no hard shadow -- a milky white glowing globe, not a window.
            mats[mname] = (dict(kind="translucent", base_rgb=[0.97, 0.96, 0.92], reflectance=0.85,
                                transmittance=0.65, roughness=0.22,
                                note="ASSUMED milky white opal glass shade, lit from inside") if f.kind == "PEN-GLOBE" else
                           dict(kind="emissive", base_rgb=[0.95, 0.93, 0.90], emission_lm_per_m2=round(record.flux_lm / area, 1),
                                cct_k=cct, note="opal diffuse emitter, %d lm (GENERIC)" % f.lumens))
            cz = f.z + r if f.kind not in ("SCONCE", "WALL-READ") else f.z
            # RF defect 2: a 16x10 faceted sphere with flat normals read as a low-poly paper ball (n02/n03/n19).
            # Globes get a 48x28 shell and smooth shading; the geometry is still the same r sphere.
            globe = f.kind == "PEN-GLOBE"
            mesh("lamp-" + f.id, mname, sphere(f.x, f.y, cz, r, *((48, 28) if globe else (16, 10))), "fixture", room=f.room,
                 label="fitting " + f.id, layer=f.layer, kind="light-diffuser", **(dict(smooth_shaded=True) if globe else {}))
            if f.kind == "PEN-GLOBE":
                inner = r * housing["inner_ratio"]
                ename = "opal-inner-%d" % cct
                mats[ename] = dict(kind="emissive", base_rgb=[1, 0.96, 0.88],
                                   emission_lm_per_m2=round(record.flux_lm / (4 * math.pi * inner**2), 1), cct_k=cct)
                mesh("bulb-" + f.id, ename, sphere(f.x, f.y, cz, inner, 24, 14), "fixture", room=f.room,
                     label="lamp inside opal globe", layer=f.layer, kind="light-bulb", smooth_shaded=True)
            if f.kind == "WALL-READ" and f.room == "parents-bed":
                # Client FINAL 2026-11-26 (R3): the arm is CLAMPED TO THE HEAD PANEL's top rail (no wall beside the head: glass and piers).
                # A vertical post from the rail's top face up to the lamp's height, then a short horizontal arm to the shade.
                head = F.footprint(it_all["pb-bed"])[3]
                yp = head - JOINERY_BED["panel_t"] / 2000.0              # the panel's mid-thickness (the head is the +y end)
                ztop = LZ["GF"] + JOINERY_BED["panel_z1"] / 1000.0
                hw = housing["bracket_half_width"]
                mesh("bracket-" + f.id, "brass", box_faces(f.x - hw, yp - hw, ztop, f.x + hw, yp + hw, f.z + hw), "fixture", room=f.room,
                     label="ASSUMED reading-light clamp post on the head panel " + f.id, kind="rail-bracket")
                mesh("arm-" + f.id, "brass", round_tube((f.x, yp, f.z), (f.x, f.y, f.z), 0.008), "fixture", room=f.room,
                     label="ASSUMED reading-light arm " + f.id, kind="lamp-arm")
            elif f.kind == "WALL-READ":
                wall_y = (F.footprint(it_all["library-daybed"])[1] if f.room == "bar-alcove" else
                          lay["rooms"]["parents-bed"]["rect"][1])
                mesh("bracket-" + f.id, "brass", box_faces(f.x - housing["bracket_half_width"], wall_y, f.z - housing["bracket_half_width"],
                     f.x + housing["bracket_half_width"], f.y, f.z + housing["bracket_half_width"]), "fixture", room=f.room,
                     label="ASSUMED wall swing arm " + f.id, kind="rail-bracket")
            top = f.extra.get("hang_from")
            if top:
                zb = LZ[f.level] + top if top < 2.9 and f.level == "B" else top
                if f.level == "B":
                    zb = LZ["B"] + VL.CEILING if top > 0 else top
                mesh("cord-" + f.id, "black-metal", box_faces(f.x - housing["cord_radius"], f.y - housing["cord_radius"], cz + r, f.x + housing["cord_radius"],
                                                              f.y + housing["cord_radius"], zb), "fixture", room=f.room,
                     label="fitting " + f.id, kind="lamp-cord")
                mesh("canopy-" + f.id, "brass", box_faces(f.x - housing["canopy_radius"], f.y - housing["canopy_radius"], zb - housing["canopy_depth"], f.x + housing["canopy_radius"], f.y + housing["canopy_radius"],
                                                          zb), "fixture", room=f.room, label="fitting " + f.id, kind="wall-plate")
        elif f.kind == "PEN-LIN":
            Lg = k["length"]
            zb = f.z
            mesh("lamp-body-" + f.id, "black-metal", box_faces(f.x - Lg / 2, f.y - housing["half_width"], zb, f.x + Lg / 2, f.y + housing["half_width"],
                                                              zb + housing["height"]), "fixture", room=f.room,
                 label="fitting " + f.id, kind="lamp-housing")
            mname = "led-lin-%d" % cct
            mats[mname] = dict(kind="emissive", base_rgb=[1, 1, 1], emission_lm_per_m2=round(
                record.flux_lm / ((Lg - 2 * housing["diffuser_end"]) * housing["half_width"]), 1), cct_k=cct, note="linear pendant diffuser, %d lm (GENERIC)" %
                f.lumens)
            mesh("lamp-" + f.id, mname, [quad_down(f.x - Lg / 2 + housing["diffuser_end"], f.y - housing["diffuser_half_width"], f.x + Lg / 2 - housing["diffuser_end"],
                                                   f.y + housing["diffuser_half_width"], zb + housing["diffuser_z"])], "fixture", room=f.room,
                 label="fitting " + f.id, layer=f.layer, kind="light-diffuser", surface=True, occupied_side=(0,0,-1))
            ceil = LZ["B"] + VL.CEILING
            for s in (-1, 1):
                mesh("wire-%s-%d" % (f.id, s), "black-metal", box_faces(f.x + s * housing["wire_span"] - housing["wire_radius"], f.y - housing["wire_radius"], zb + housing["height"],
                                                                         f.x + s * housing["wire_span"] + housing["wire_radius"], f.y + housing["wire_radius"], ceil),
                     "fixture", room=f.room, label="fitting " + f.id, kind="lamp-wire")
        elif record.mount == "strip":
            lights.append(dict(id=f.id, room=f.room, layer=f.layer, type="line", position=list(record.render_position),
                               aim=_unit(f.aim), size=[housing["width"], f.length], length_dir=list(f.along), spread_deg=housing["spread"],
                               lumens=round(record.flux_lm, 1), cct_k=cct, cri=k["cri"], product=pinfo, dimmer=1.0))
            if f.kind == "STORE-BATTEN":
                mesh("batten-body-" + f.id, "white-paint-joinery",
                     box_faces(f.x - f.length / 2, f.y - housing["half_width"], f.z,
                               f.x + f.length / 2, f.y + housing["half_width"], f.z + housing["height"]),
                     "fixture", room=f.room, label="ASSUMED opal LED storage batten body", layer=f.layer, kind="lamp-housing")
                for end, sx in enumerate((f.x - f.length / 2 + housing["mount_end"], f.x + f.length / 2 - housing["mount_end"])):
                    top = VL.ceiling_z(f.level, sx, f.room, f.y, lay, sp)
                    mesh("batten-mount-%s-%d" % (f.id, end), "white-paint-joinery",
                         box_faces(sx - housing["mount_half_width"], f.y - housing["mount_half_width"], f.z + housing["mount_z"],
                                   sx + housing["mount_half_width"], f.y + housing["mount_half_width"], top),
                         "fixture", room=f.room, label="ASSUMED batten soffit mount", layer=f.layer, kind="rail-bracket")
                mesh("batten-diffuser-" + f.id, "opal-strip",
                     [quad_down(f.x - f.length / 2 + housing["diffuser_end"], f.y - housing["diffuser_half_width"],
                                f.x + f.length / 2 - housing["diffuser_end"], f.y + housing["diffuser_half_width"], f.z + housing["diffuser_z"])],
                     "fixture", room=f.room, label="ASSUMED opal LED storage batten diffuser", layer=f.layer, kind="light-diffuser", surface=True, occupied_side=(0,0,-1))
            if f.kind == "BACK" and f.room == "bar-alcove":
                mesh("detail-cabinet-led-" + f.id, "opal-strip", box_faces(
                    f.x - f.length / 2, f.y + housing["cabinet_rear"], f.z + housing["body_bottom"],
                    f.x + f.length / 2, f.y + housing["cabinet_front"], f.z + housing["body_top"]), "fixture", room=f.room,
                    label="ASSUMED concealed LED strip behind library shelf books", kind="led-strip")
            if f.kind == "BACK" and "under-stair bay" in f.why:
                mesh("detail-store-led-" + f.id, "opal-strip", box_faces(
                    f.x - f.length / 2, f.y - housing["storage_half_width"], f.z + housing["body_bottom"],
                    f.x + f.length / 2, f.y + housing["storage_half_width"], f.z + housing["body_top"]), "fixture", room=f.room,
                    label="ASSUMED internal LED strip in open storage bay", layer=f.layer, kind="led-strip")
        elif record.mount == "wall-marker":
            w, h = housing["width"], housing["height"]
            mname = "marker-%d" % cct
            mats[mname] = dict(kind="emissive", base_rgb=[1, 1, 1], emission_lm_per_m2=round(record.flux_lm / (w * h), 1),
                               cct_k=cct, note="recessed wall marker, %d lm (GENERIC)" % f.lumens)
            ay = f.aim[1]
            # flush on the wall face behind it (the design's offset left path markers 21 mm proud of the wall)
            faces_ = [w[3] if ay > 0 else w[1] for w in walls_by_level[f.level] if w[0] <= f.x <= w[2] and
                      abs((w[3] if ay > 0 else w[1]) - f.y) < 0.1]
            fy = min(faces_, key=lambda v: abs(v - f.y)) if faces_ else f.y
            yy = fy + (housing["face_offset"] if ay > 0 else -housing["face_offset"])
            face = [[f.x - w / 2, yy, f.z - h / 2], [f.x + w / 2, yy, f.z - h / 2], [f.x + w / 2, yy, f.z + h / 2],
                    [f.x - w / 2, yy, f.z + h / 2]]
            if ay > 0:
                face = face[::-1]
            mesh("marker-" + f.id, mname, [face], "fixture", room=f.room, label="fitting " + f.id, layer=f.layer, kind="wall-marker", surface=True, occupied_side=(0,ay,0))
    notes.append("Photometry: iGuzzini Laser Evo D75 (DL AAK3EW, DLN AAIIA6, ADJ AAHENX; verified LDTs); wall "
                 "washer positions use AAK3EW as a stated substitute; strips, pendants, sconces and markers are "
                 "GENERIC (named in each caption).")

    scene = {"schema": "villa-render/1", "id": "D1", "garden_source": GARDEN_SOURCE, "north": {"model_y_bearing_deg": orientation_record()["true_north"]["model_y_bearing_deg"]},
             "garden_g6": land_plan["g6"],
             "garden_zones": {**land_plan["beds"], **land_plan["accent_beds"], **land_plan["paths"]},
             "garden_sun_evidence": {"geometry_sha256": sun_study.geometry_sha256, "dates": list(DATES), "step_hours": 1, "timezone": "UTC+02:00", "plants": land_plan["plant_light_review"]},
             "garden_camera_domain": {
                 "yard_polygon_m": LAND.YARD, "ground_m": LAND.GROUND, "upper_datum_m": 0.0,
                 "rooms": {name: {"rect_m": room["rect"], "ground_m": LZ[room["level"]], "height_m": 2.8}
                           for name, room in lay["rooms"].items()}},
             "mounting_hosts": {hid: asdict(host) for hid, host in stair_hosts.items()},
             "library_root": "$HOME/archpipe/assets/library", "materials": mats, "meshes": meshes,
             "diagnostic_meshes": diagnostic_meshes, "lights": lights,
             "garment_modules": garment_modules, "dressing_wardrobes": dressing_wardrobes,
             "garment_contents_version": "closed/1",
             "part_failures": meshes.failures,
             "props": props(lay) + land_props, "models": models, "cloth": cloth, "curtains": curtains, "views": views,
             "exposure_mode": "set-metered", "exposure": EXPOSURE, "sky": {"day": "nishita",
                                           "evening": {"hdri": "belfast_sunset_puresky.exr", "horizontal_lux": 30.0},
                                           "night": {"hdri": "dikhololo_night.exr", "horizontal_lux": 0.3}},
             "measurement_maintenance_factor": VL.MF,
             "measurement_points": [dict(room=room, card=card, position=[x, y, z], label=label,
                                         required_lux=VL.card_value(card), host_item=host,
                                         host_reference=('rim' if card in ('ies-res-kitchen-sink-300',
                                                         'ies-res-vanity-grooming-300') else 'top'))
                                    for room, card, x, y, z, label, host in VL.task_points(lay, with_hosts=True)],
             "notes": notes + ["Selected furniture products use measured native glTF bounds and uniform scale; "
                               "rejected choices remain PROCEDURAL STAND-INS with recorded reasons. Joinery and "
                               "sanitaryware remain procedural. Pulls, taps, leg styles, sink "
                               "and cushion forms are ASSUMED details inside each checked envelope.",
                               "Finishes are ASSUMED from the taste profile (no finishes answers yet).",
                               "Dressing (plants, books, vases, art, pillows) is not design."]}
    from ..task_probe import author_bindings, bind_planes, require_clear_probes
    author_bindings(scene)
    _seat_recessed_on_soffit(scene)
    # The mounting, assembly and furniture passes are data: archpipe.model.passes.PASSES (order, inputs, knowledge
    # files). Current lighting records replace historical C4 pair placements only; the client's current vanity decision
    # replaces the retired fittings only after the frozen C4 approvals. See docs/lanes/L2-model.md.
    from ..model import passes as _passes
    from . import garden_swing, garden_g6
    from .sanitary_relocation import input_revision
    pass_ctx = dict(lay=lay, sp=sp, finish=FINISH, furniture=list(it_all.values()))
    scene = _passes.run_stage("mounting", scene, pass_ctx)
    failures = indoor_plant_violations(scene['props'], lay, scene)
    if failures:
        raise ValueError('indoor plant placement after mounting: ' + '; '.join(failures))
    from ..model import circulation as _circ
    failures = [_circ.describe(r) for r in _circ.pinches(lay)]
    if failures:
        raise ValueError('staged circulation: ' + '; '.join(failures))
    scene = _passes.run_stage("assembly", scene, pass_ctx)
    g4d_failures=garden_g4d.scene_findings(scene)
    if g4d_failures:raise ValueError('G4d garden records: '+ '; '.join(g4d_failures))
    swing_failures=garden_swing.scene_findings(scene)
    if swing_failures:
        raise ValueError('hanging swing: '+str(swing_failures))
    from .garden_render_review import subject_visibility_findings, subject_frame_findings
    visibility_failures=[f for view in scene['views'] for f in subject_visibility_findings(view,scene)+subject_frame_findings(view,scene)]
    if visibility_failures:
        raise ValueError('garden subject visibility: '+str(visibility_failures))
    from .render_views import scene_wall_hosts, wall_sightline_findings
    walls = scene_wall_hosts(scene)
    wall_failures = [f for view in scene['views'] for f in wall_sightline_findings(view, walls)]
    if wall_failures:
        raise ValueError('camera wall sightline: ' + '; '.join(wall_failures))
    garments.integrate(scene)
    garment_failures = garments.contents_findings(dressing_wardrobes, scene['meshes'])
    if garment_failures:
        raise ValueError('Dressing physical contents: ' + '; '.join(garment_failures))
    if GARDEN_SOURCE != "ldb":       # the G6 sun study and wall evidence describe the previous garden; the decided garden's sun/shade is LDS's analysis, not this scene's
        final_sun_study=SunStudy(scene)
        scene["garden_sun_evidence"]["geometry_sha256"]=final_sun_study.geometry_sha256
        scene["garden_sun_evidence"]["plants"]=audit_plants(list({p["id"]:p for p in land_plan["plants"]+[m for m in land_meshes if m.get("part_kind")=="climber"]}.values()),final_sun_study)
        scene['garden_g6']['sun_evidence']=garden_g6.wall_sun_evidence(final_sun_study)
        g6_failures=garden_g6.scene_findings(scene)
        if g6_failures:raise ValueError('G6 physical garden: '+str(g6_failures))
    from ..orientation_guard import scene_findings as orientation_findings
    naming_failures=orientation_findings(scene)
    if naming_failures:
        raise ValueError("garden orientation: "+str(naming_failures))
    # Check the lighting handoff again after every later assembly migration.
    from ..fixture_record import vanity_scene_findings
    with input_revision(False):
        emitter_failures = vanity_scene_findings(scene, [f.record for f in VL.design(lay)])
    if emitter_failures:
        raise ValueError("Final fixture records: " + "; ".join(emitter_failures))
    if bed_replacements:
        from ..beds import integrate_bed_models
        scene=integrate_bed_models(scene,bed_replacements,lay,sp,list(it_all.values()))
    elif any(m.get('role')=='bed' for m in scene['models']):
        from ..beds import bed_room_review
        scene['bed_room_review'] = bed_room_review(scene,lay,sp,list(it_all.values()))
        if not scene['bed_room_review']['ok']:
            raise ValueError('real bed frame fails fixed room: '+json.dumps(scene['bed_room_review']))
    from copy import deepcopy
    scene['authoring_room_context']=deepcopy(dict(layout=lay,specification=sp,furniture=list(it_all.values())))
    scene=_passes.run_stage("furniture",scene,dict(pass_ctx,furniture=list(it_all.values())))
    # Mounting and assembly passes can mutate faces or replace the working
    # list. Re-admit the actual final values; a cached historical collection
    # cannot certify the exported scene. Keep the strict sink on the result.
    admitted = PartMeshList(collect=collect_part_failures)
    admitted.extend(scene['meshes'])
    scene['meshes'] = admitted
    scene['part_failures'] = admitted.failures
    scene['part_exemptions'] = [dict(id=m['id'], kind=m['part_kind'], **m['proxy_exemption'])
                               for m in admitted if m.get('proxy_exemption')]
    from ..imported_appearance import bind_scene
    bind_scene(scene)
    from ..drape_appearance import bind_scene as bind_drape, require_scene as require_drape
    bind_drape(scene)
    require_drape(scene)
    bind_planes(scene)
    require_clear_probes(scene)
    # Element identity (lane P2): additive fields, attached last so no pass, receipt or appearance record that
    # copies or hashes mesh attributes ever sees them (furniture_stage2 and draped_appearances do).
    model_ids = _live_model_ids(lay, sp, it_all, land_plan, land_props)
    scene['element_contract'] = element_contract(lay, scene, model_ids)
    EID.attach(scene, id_registry, model_ids, declared_ids)
    EID.tag_non_model(scene)
    return scene


# Model luminaires that are legitimately light only in this scene (lane SC decision, one reason per class). A check that
# asks "is every modelled element built?" reads these as intended, not as a lost element.
LIGHT_ONLY = {
    "COVE": "concealed LED strip behind the cove fascia, which is built (ceiling-<room> lip); the strip is never visible",
    "NL": "recessed night-light strip in the skirting line; no visible body",
    "TOE": "toe-kick LED strip recessed behind the plinth; no visible body",
    "RAIL": "LED strip inside the wardrobe, under the hanging rail; the wardrobe carcass is solid in the scene",
    "MIRROR": "model places the bar 47 mm off the wall face with no host; a body would float (open item for the lighting lane)",
    "VSTRIP-ext": "the model puts the strip 20 mm behind the wall plane its wardrobe stands against; a body there fails the "
                  "mounting host guard (finished-face error 32 mm). Position is the lighting lane's (open item)",
}


def _vstrip_unhosted(f):
    return f.kind == "VSTRIP" and "-ext-" in f.id


def _light_only_reason(f):
    key = "VSTRIP-ext" if _vstrip_unhosted(f) else f.kind
    return dict(kind=f.kind, reason=LIGHT_ONLY[key]) if key in LIGHT_ONLY else None


def element_contract(lay, scene, model_ids):
    """Which model elements the scene carries other than as a mesh: imported prop assets (scene['props'], placed from
    the asset library at the stated position) and luminaires that are light only (LIGHT_ONLY). A prop is listed under the
    model id it stands for (`prop-<id>`, or `plant-<id>` for landscape plants); one the model does not hold (benches) is
    `non_model_props`, never an `imported_props` entry naming an element that is not there (RV1 K09 fails that)."""
    from .sanitary_relocation import input_revision
    with input_revision(False):
        light_only = {"lum-" + f.id: r for f in VL.design(lay) if (r := _light_only_reason(f))}
    imported, non_model = {}, {}
    for p in scene.get("props", []):
        entry = dict(asset=p["asset"], position=p["position"])
        mid = next((m for m in ("prop-" + p["id"], "plant-" + p["id"]) if m in model_ids), None)
        (imported.__setitem__(mid, entry) if mid else non_model.__setitem__("prop-" + p["id"], entry))
    return dict(light_only=light_only, imported_props=imported, non_model_props=non_model)


def _live_model_ids(lay, sp, items, land_plan, land_props):
    """Ids of the design-model elements, derived from the same live sources as model.api.generate (no snapshot)."""
    from ..model import spec_source as SS, fit_source as FS
    ids = {e.id for e in SS.all_from_spec(lay, sp, finish=FINISH)}
    ids |= {"furn-" + it["id"] for it in items.values()}
    from .sanitary_relocation import input_revision
    with input_revision(False):          # the model's lighting records (the build itself runs with the revision on)
        ids |= {"lum-" + f.id for f in VL.design(lay)}
    ids |= {"prop-" + p["id"] for p in props(lay)}
    ids |= {"plant-" + p["id"] for p in land_plan.get("plants", [])}
    ids |= {"plant-" + p["id"] for p in land_props if "species" in p}
    ids |= {e.id for e in FS.garden_zones(land_plan)}
    return ids


def apply_vanity_decision(scene, fixtures):
    """Replace side pairs through the shared records, on measured wall hosts.

    Dimensions are metres; flux is lumens. The casing is a closed rear plate
    and four closed perimeter rails surrounding a closed opal diffuser.
    This generic bar and its optical distribution remain ASSUMED.
    Historical migration receipts retain their original identifiers.
    """
    from .mounting import Host, Finish, MountItem, binding
    from .fitting_mounting import points
    from ..fixture_record import VANITY_DECISION_SOURCE, vanity_scene_findings
    by = {m['id']:m for m in scene['meshes']}
    replacements = []
    for fixture in fixtures:
        record = fixture.record
        extra = dict(record.extra)
        if not extra.get('over_mirror'):
            continue
        retired = extra['retired_fixture_ids']
        # Reuse the actual finite host already built for this wall, including
        # its physical finish layer; never infer support from a room outline.
        root = by['lamp-'+retired[0]]
        host_record = scene['mounting_hosts'][root['mounting']['host_id']]
        host = Host(host_record['id'],host_record['kind'],tuple(host_record['structural_point']),
                    tuple(host_record['normal']),Finish(**host_record['finish']))
        normal = record.aim[0]
        wall = host.structural_point[0]+host.normal[0]*host.finish.thickness_m
        if abs(wall-extra['finished_wall']) > 1e-6 or host.normal != (normal,0,0):
            raise ValueError(record.id+': authored and measured finished wall disagree')
        h = record.housing
        x,y,z = record.position
        half_length, depth, height, inset = h['length']/2,h['half_depth'],h['half_height'],h['diffuser_inset']
        def box(a,b,c,d,e,f):
            return box_faces(min(a,d),b,c,max(a,d),e,f)
        back, front = x-normal*depth, x+normal*depth
        rear_end = back+normal*inset
        body_faces = box(back,y-half_length,z-height,rear_end,y+half_length,z+height)
        for low,high in ((z-height,z-height+inset),(z+height-inset,z+height)):
            body_faces += box(rear_end,y-half_length,low,front,y+half_length,high)
        for low,high in ((y-half_length,y-half_length+inset),(y+half_length-inset,y+half_length)):
            body_faces += box(rear_end,low,z-height+inset,front,high,z+height-inset)
        diffuser_faces = box(x-depth+inset,y-half_length+inset,z-height+inset,
                             x+depth-inset,y+half_length-inset,z+height-inset)
        area = 2*((h['length']-2*inset)*(2*depth-2*inset)
                  +(h['length']-2*inset)*(2*height-2*inset)
                  +(2*depth-2*inset)*(2*height-2*inset))
        material = 'opal-'+record.id
        scene['materials'][material] = dict(kind='emissive',base_rgb=[.95,.93,.90],
            emission_lm_per_m2=record.flux_lm/area,cct_k=record.cct_k,
            note=f'ASSUMED generic linear bar; {record.flux_lm:g} lm effective; '+VANITY_DECISION_SOURCE)
        members = []
        for prefix,faces,mat,kind in (('body-',body_faces,'black-metal','lamp-housing'),
                                     ('lamp-',diffuser_faces,material,'light-diffuser')):
            mid = prefix+record.id
            projection = min((p[0]-wall)*normal for p in points(dict(faces=faces)))
            members.append(dict(id=mid,faces=faces,material=mat,group='fixture',room=record.room,
                label='ASSUMED generic over-mirror LED bar '+record.id,part_kind=kind,layer=fixture.layer,
                mounting=dict(binding(MountItem(mid),host,max(0,projection),
                                      'surface-mounted' if projection < 1e-9 else 'wall-hung'),
                              assembly_root='body-'+record.id,
                              projection_basis='Complete bar authored from the measured finished wall'),
                decision_source=VANITY_DECISION_SOURCE))
        scene['meshes'][:] = [m for m in scene['meshes'] if not any(m['id'].endswith('-'+fid) for fid in retired)]
        scene['lights'][:] = [light for light in scene['lights'] if light['id'] not in retired]
        scene['meshes'].extend(members)
        replacements.append(dict(id=record.id,retired=list(retired),source=VANITY_DECISION_SOURCE,
                                 effective_lumens=record.flux_lm,kelvin=record.cct_k))
    scene['vanity_client_decisions'] = replacements
    scene['notes'].append('CLIENT DECISION 2026-10-08: two ASSUMED generic over-mirror linear LED bars; '
                          'no manufacturer product verified; existing generic isotropic photometry family. '
                          'Finite diffuser/casing transport has not been independently calibrated.')
    failures = vanity_scene_findings(scene,[f.record for f in fixtures])
    if failures:
        raise ValueError('; '.join(failures))


def _seat_recessed_on_soffit(scene):
    """Guard that the authored fittings and cords already reach the ceiling rendered above them."""
    from . import render_support as S
    import numpy as np
    shell = [m for m in scene["meshes"] if m["group"] in ("shell", "context")]
    tris, owner = S._triangles(shell)
    surf = S._Surfaces(tris, owner)
    by = {m["id"]: m for m in scene["meshes"]}
    moved = []
    for L in scene["lights"]:
        if ("fix-" + L["id"]) not in by:
            continue
        x, y, _ = L["position"]
        fix = by["fix-" + L["id"]]
        zf = fix["faces"][0][0][2]
        m = surf.down & (surf.lo[:, 0] <= x) & (x <= surf.hi[:, 0]) & (surf.lo[:, 1] <= y) & (y <= surf.hi[:, 1])
        above = []
        for t in surf.t[m]:
            (ax, ay, az), (bx, by_, bz), (cx, cy, cz) = t
            d = (by_ - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(d) < 1e-12:
                continue
            l1 = ((by_ - cy) * (x - cx) + (cx - bx) * (y - cy)) / d
            l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / d
            if min(l1, l2, 1 - l1 - l2) < -1e-6:
                continue
            zz = l1 * az + l2 * bz + (1 - l1 - l2) * cz
            if zf - 0.02 < zz < zf + 0.6:
                above.append(zz)
        if not above:
            continue
        dz = min(above) - zf - 0.0015
        if abs(dz) < 0.012:
            continue
        moved.append("%s %+.0f mm" % (L["id"], dz * 1000))
    # A pendant cord must reach the actual ceiling above its canopy.
    for mid in [m["id"] for m in scene["meshes"] if m["id"].startswith("cord-")]:
        cord = by[mid]
        pts = [v for f in cord["faces"] for v in f]
        x = sum(v[0] for v in pts) / len(pts)
        y = sum(v[1] for v in pts) / len(pts)
        top = max(v[2] for v in pts)
        m = surf.down & (surf.lo[:, 0] <= x) & (x <= surf.hi[:, 0]) & (surf.lo[:, 1] <= y) & (y <= surf.hi[:, 1])
        above = []
        for t in surf.t[m]:
            (ax, ay, az), (bx, by_, bz), (cx, cy, cz) = t
            d = (by_ - cy) * (ax - cx) + (cx - bx) * (ay - cy)
            if abs(d) < 1e-12:
                continue
            l1 = ((by_ - cy) * (x - cx) + (cx - bx) * (y - cy)) / d
            l2 = ((cy - ay) * (x - cx) + (ax - cx) * (y - cy)) / d
            if min(l1, l2, 1 - l1 - l2) < -1e-6:
                continue
            zz = l1 * az + l2 * bz + (1 - l1 - l2) * cz
            if zz > top - 0.02:
                above.append(zz)
        if not above or abs(min(above) - top) < 0.012:
            continue
        dz = min(above) - top
        moved.append("%s cord %+.0f mm" % (mid[5:], dz * 1000))
    if moved:
        raise ValueError("Lighting spec does not match rendered ceiling: " + ", ".join(moved))
    return moved


def _unit(v):
    L = math.sqrt(sum(c * c for c in v)) or 1.0
    return [round(c / L, 4) for c in v]


def in_door_opening(sp, lv, x, y, room):
    """(x, y) stands in the opening of one of `room`'s own doors: within its leaf width less 0.25 m each side (at 0.12 the jamb sat inside the near clip: a black band) and
    within 0.35 m of the wall line."""
    for d in sp["doors"]:
        if d["level"] != lv or d.get("garden") or room not in (d.get("rooms") or []):
            continue
        h = F._door_axis(d) == "h"
        along, across = (x - d["x"], y - d["y"]) if h else (y - d["y"], x - d["x"])
        if abs(along) <= d["width"] / 2 - 0.25 and abs(across) <= 0.35:
            return True
    return False


def frame(lay, pos, tgt, lv, subjects, sensor_mm, lens_mm):
    """Where a photographer with a 24 mm lens would stand to hold the view's subjects: the authored camera first;
    if any subject corner falls outside the frame, the standing point in the same room (0.30 m clear of walls and
    columns, 0.15 m clear of furniture) or in one of its door openings (0.12 m clear of the jambs) and the aim within +-20 deg of the authored one that keep the most of every
    subject in frame, nearest the authored point on ties. What still cannot fit is reported by the views guard."""
    sp = RS.build(lay)
    walls = F._walls(sp, lv) + F._columns()
    items = {i["id"]: i for i in F.layout(lay)}
    pieces = [F.footprint(i) for i in items.values() if i["level"] == lv]
    rooms = [r["rect"] for r in lay["rooms"].values() if r["level"] == lv]
    home_id = next((rid for rid, r in lay["rooms"].items() if r["level"] == lv and
                    r["rect"][0] <= pos[0] <= r["rect"][2] and r["rect"][1] <= pos[1] <= r["rect"][3]), None)
    home = lay["rooms"][home_id]["rect"] if home_id else None
    corners = [c for sid in subjects if sid in items for q in [F.footprint(items[sid])]
               for c in ((q[0], q[1]), (q[2], q[1]), (q[0], q[3]), (q[2], q[3]))]
    half = math.atan(sensor_mm / 2 / lens_mm)
    yaw0 = math.atan2(tgt[1] - pos[1], tgt[0] - pos[0])
    dist = math.hypot(tgt[0] - pos[0], tgt[1] - pos[1])

    def near(q, x, y, c):
        return q[0] - c < x < q[2] + c and q[1] - c < y < q[3] + c

    def ok(x, y):
        if any(near(q, x, y, 0.15) for q in pieces):
            return False
        if near(home, x, y, 0.0):
            return not any(near(q, x, y, 0.30) for q in walls)
        # or standing IN a door opening of the room (within its leaf width less 0.25 m each side (at 0.12 the jamb sat inside the near clip: a black band), within 0.35 m of
        # the wall line), as a photographer does in a small room; never behind a wall
        return in_door_opening(sp, lv, x, y, home_id)

    def miss(x, y, yaw):
        out = 0.0
        for qx, qy in corners:
            a = (math.atan2(qy - y, qx - x) - yaw + math.pi) % (2 * math.pi) - math.pi
            out += max(0.0, abs(a) - half)
        return out

    def widest(x, y, yaw):
        return max(abs((math.atan2(qy - y, qx - x) - yaw + math.pi) % (2 * math.pi) - math.pi) for qx, qy in corners)

    if not corners or home is None or miss(pos[0], pos[1], yaw0) == 0.0:
        return list(pos), list(tgt), False, (math.degrees(widest(pos[0], pos[1], yaw0)) if corners else 0.0)
    best = None
    x = home[0] - 0.3
    while x <= home[2] + 0.3:
        y = home[1] - 0.3
        while y <= home[3] + 0.3:
            if ok(x, y):
                for dyaw in range(-20, 21, 5):
                    yaw = yaw0 + math.radians(dyaw)
                    key = (round(miss(x, y, yaw), 3), math.hypot(x - pos[0], y - pos[1]) + abs(dyaw) / 100)
                    if best is None or key < best[0]:
                        best = (key, x, y, yaw)
            y += 0.1
        x += 0.1
    if best is None:
        return list(pos), list(tgt), False, math.degrees(widest(pos[0], pos[1], yaw0))
    _, x, y, yaw = best
    return ([round(x, 3), round(y, 3)], [round(x + dist * math.cos(yaw), 3), round(y + dist * math.sin(yaw), 3)],
            "doorway" if not near(home, x, y, 0.0) else True, math.degrees(widest(x, y, yaw)))


def generator_rotation(rot):
    """villa_furnish `rot` -> archpipe.furniture `rotation`. Both put the front at local +y and the back (a bed's
    headboard) at local -y; the generator turns anticlockwise. So 0 and 180 map to themselves, -90 (front +x) to 270
    and 90 (front -x) to 90. The first map swapped 0 and 180: the parents' bed rendered with its headboard at the
    foot and the duvet draped over it (client: "duvet flying on the end")."""
    return {0: 0, 180: 180, -90: 270, 90: 90}[rot]


def generated_components(src, kind, hh=None):
    from .. import furniture as FG
    if src.get("joinery"):
        hh = JOINERY_BED_H                  # the envelope runs up to the headboard top, whatever height the caller passes
    return FG.build_furniture({"id": src["id"], "type": kind, "at": [src["cx"] * 1000, src["cy"] * 1000],
                               "size": [src["w"] * 1000, src["d"] * 1000],
                               "height": (hh or src["h"]) * 1000, "rotation": generator_rotation(src["rot"]),
                               **({"joinery": True} if src.get("joinery") else {})})


def bed_part_kind(part, mat, furniture_type):
    """Physical kind of a generated bed's mesh: the joinery bed's trays are door-leaf fronts and carcass linings, its upholstered panel a wall panel."""
    if part.startswith("pillow"):
        return "pillow"
    if part.startswith("tray-"):
        return "door-leaf" if mat == "walnut-grain-x" else "cabinet-carcass"
    return "wall-panel" if part == "headboard-panel" else furniture_type


JOINERY_BED_H = 0.90        # m: the parents' joinery bed's envelope height (the head panel's top = the window sill, client R3)
JOINERY_TRAY_PULL = 0.25    # m: the east tray pulled out for the close view (furniture.JOINERY_BED["tray_pull_m"])
TRAY_OPEN_PREFIX = "tray-open-e-"
TRAY_VIEW = "n18-parents-tray-open"
PB_DUVET_OVER, PB_DUVET_FOOT = 0.03, 0.0   # m: the parents' duvet cut beyond the mattress sides / the bed foot (see _build)
# Open-curtain stacks parked off the route (client 2026-11-25, lead decision): curtain id -> the side the whole open stack
# is drawn to, and the x its stacks must not start west of. The parents' south window has the SW column and the 0.77 m west passage on its west side; a stack there
# leaves 0.58-0.63 m on the only way round the bed foot, so both leaves draw to the east pier, past the vanity.
# R3 (client FINAL 2026-11-26): that window (curtain-parents-bed-01, the window wall) now has a roller blackout and fixed side drapes on its piers
# (see `fixed_drapes` in _build), and the bed foot is no longer beside it: nothing is parked.
CURTAIN_PARK = {}   # curtain id -> (side, x where the parked stacks may start)
KITCHEN_ROOMS = ("kitchen", "kitchen-island", "dirty-kitchen")
# rug slot of the client's schedule per room; the cinema carpet is a design finish, not a schedule slot
SOFA_SCHEDULE = {"living-sofa": ("living-sofa", 1), "lounge-sofa": ("lounge-sofa", -1), "study-sofa": ("study-sofa", 1),
                 "cinema-sofa": ("cinema-sofa", -1), "library-daybed": ("library-daybed", 1)}
RUG_MATERIAL = {"lounge": "fin-rug-lounge", "living": "fin-rug-living", "parents-bed": "fin-rug-parents-bedroom",
                "kids-a": "fin-rug-living"}


SPLASH_T = 0.012          # backsplash slab thickness (Marazzi Grande Marble Look is 6.5 mm; 12 mm with its adhesive bed)


def part_material(f, part):
    """Scene material of one furniture part under the client's finish mix (2026-11-23).

    The stand-in table below still decides WHICH role a part plays (worktop, front, timber, ...); here the kitchen zone's
    carcass timber, the fronts and the tall units take EGGER Dijon Walnut (client 2026-11-24, reference image23), and a laminate
    front used outside the kitchen is joinery timber (C).
    """
    mat = _stand_in_part_material(f, part)
    if mat == "brass" and f["room"] == "parents-ensuite":
        return "brass-ensuite"            # client 2026-11-24: the Gessi316 brass finish, same geometry
    if f["room"] in KITCHEN_ROOMS and mat in ("walnut", "oak", "walnut-grain-x", "greige-lacquer"):
        return "fin-kitchen-front-x" if part in ("top", "shelf", "apron") or mat.endswith("-x") else "fin-kitchen-front"
    if mat == "greige-lacquer" and f["room"] not in KITCHEN_ROOMS:
        return "walnut"
    return mat


def _stand_in_part_material(f, part):
    t, room = f["type"], f["room"]
    # detailed-builder parts (villa_furniture_detail): fittings share one finish across the house
    if part in ("handle", "tap", "pull"):
        return "brass"
    if part == "glass-door":
        return "glass-guard"
    if part in ("door-frame", "nook-side", "nook-top"):
        return "walnut"
    if part in ("mattress", "cushion") and t == "daybed_nook":
        return "linen"
    if part in ("gas-lift", "spoke", "caster", "arm-post"):
        return "black-metal"
    if part in ("seat-mesh", "back-mesh", "armrest"):
        return "charcoal-fabric"
    if part in ("hob", "single-induction", "oven-glass", "microwave-glass"):
        return "screen-black"
    if part == "sink":
        return "black-metal"
    if part == "leg" and (t.startswith("sofa") or t in ("armchair", "recliner")):
        return "black-metal"
    if f["type"] == "chair":
        return "walnut" if part in ("leg", "back") else "boucle"
    if f["type"] == "stool":
        return "leather-brown" if part == "seat" else "brass"
    if t.startswith("bed_"):
        if "mattress" in part:
            return "bedding-white"
        if room in ("kids-a", "kids-b"):
            # RF defect 5 (v06/v13): the bunk and kids' bed read as a plain white box. The beds-report procedural
            # fallback is the only bunk that fits the room (both licensed bunk assets fail the fit checks), so it
            # keeps its geometry and takes the kids' desk wood (oak), grain along the rails.
            return "oak-grain-x"
        return "oak"
    if t.startswith("sofa") or t in ("armchair", "recliner"):
        if room == "cinema":
            return "charcoal-fabric"
        if room == "study-game":
            return "sage-fabric"
        return "boucle" if room in ("lounge", "living") and t.startswith("sofa") else "linen"
    if t == "coffee_table":
        return "walnut" if part != "leg" else "black-metal"
    if t in ("dining_6x",):
        return "walnut"
    if t == "desk":
        if part == "cable-tray":
            return "black-metal"
        return "walnut" if room in ("study-game", "parents-bed") else "oak"
    if t == "island":
        return "marble-white" if part in ("worktop", "waterfall-end") else ("black-metal" if part == "plinth" else "walnut")
    if t == "base_run":
        if part == "worktop":
            return "marble-white"
        if part == "plinth":
            return "black-metal"
        return "greige-lacquer"
    if t in ("bookcase", "daybed_nook", "joinery_end_panel"):
        return "walnut"
    if t in ("pantry_shelving", "store_shelving"):
        if part in ("storage-box", "tool-case"):
            return "linen" if part == "storage-box" else "charcoal-fabric"
        if part.startswith("suitcase"):
            return "leather-brown"
        return "white-paint-joinery"
    if t in ("wardrobe", "tall_column"):
        if room in ("parents-dressing", "parents-dressing-ext"):
            return "walnut-grain-x"  # thin side/back panels must not sample their own 18 mm thickness
        return "oak" if room not in ("dirty-kitchen",) else "greige-lacquer"
    if t in ("sideboard", "tv_unit", "bedside_table", "window_bench"):
        return "screen-black" if part == "screen" else "walnut"
    if t == "screen":
        return "screen-black"
    if t in ("wc",):
        return "ceramic-white" if part != "flush-plate" else "brass"
    if t in ("washbasin", "washbasin_double"):
        # "walnut" (grain_axis="z") is only safe when the visible front panel's WORLD normal happens to be Y (a
        # wall running along X); against an X-normal wall it sends the panel's own ~19 mm thickness into a
        # sampled coordinate instead (archpipe.blender.grain.mapping_rotated_span) -- the vanity smear (client
        # 2026-09-28, v12-ensuite.png). "walnut-grain-x" is identity rotation: no coordinate is ever rotated, so
        # it samples the true geometry on every wall orientation, not only some.
        return "ceramic-white" if part == "basin" else "walnut-grain-x"
    if t == "bath":
        return "ceramic-white"
    if t == "shower_walkin":
        if part == "linear-drain":
            return "black-metal"
        if part == "wet-floor":
            return "marble-wet"
        return "glass-guard" if part == "glass" else ("marble-ensuite" if room == "parents-ensuite" else "marble-bath")
    if t in ("washer_dryer",):
        return "ceramic-white"
    if t in ("folding_counter",):
        return "marble-white" if part == "worktop" else "greige-lacquer"
    if t == "under_stair_storage":
        # WP4-B6: was falling through to the "oak" default (unmaterialised). Sliding doors in greige lacquer (this
        # house's other joinery-door finish, e.g. base_run's drawer/door fronts); the carcass and shelf in walnut
        # (matching bookcase/joinery_end_panel); the plinth in the same black-metal as every other plinth.
        if part == "sliding-door-pocketed":
            return "greige-lacquer"
        if part in ("storage-box", "folded-linens"):
            return "linen" if part == "folded-linens" else "oak"
        if part.startswith("suitcase"):
            return "leather-brown"
        if part.startswith("vacuum"):
            return "black-metal"
        if part == "plinth":
            return "black-metal"
        return "walnut"
    return "oak"


# ------------------------------------------------------------------ dressing
def props(lay):
    """Dressing (NOT design): placed on the checked furniture's tops or the floor beside it."""
    it = {i["id"]: i for i in F.layout(lay)}
    fp = {k: F.footprint(v) for k, v in it.items()}
    B, G = LZ["B"], LZ["GF"]
    out = []

    def add(pid, asset, x, y, z, rz=0.0, s=1.0, label=""):
        out.append({"id": pid, "asset": asset, "position": [round(x, 3), round(y, 3), round(z, 3)],
                    "rotation_deg": [0, 0, rz], "scale": s, "label": "dressing: " + (label or asset)})

    def plant(pid, asset, x, y, z, room, support_id=None, s=1.0, label=""):
        add(pid, asset, x, y, z, s=s, label=label)
        fill_defaults(out[-1], dict(indoor_plant=True, room=room, container="integrated-pot",
                                    support_id=support_id or "finished-floor"))

    def c(k):
        q = fp[k]
        return (q[0] + q[2]) / 2, (q[1] + q[3]) / 2

    x, y = c("k-island")
    add("island-bowl", "wooden_bowl_01", x + 0.6, y + 0.1, B + it["k-island"]["h"], label="bowl on the island")
    x, y = c("dining-table")
    add("dining-vase", "ceramic_vase_01", x, y, B + it["dining-table"]["h"], label="vase on the table")
    x, y = c("dining-sideboard")
    add("sideboard-vase", "ceramic_vase_03", x - 0.5, y, B + it["dining-sideboard"]["h"], label="vase on the sideboard")
    # C3: this asset has an empty black front. Omit it until licensed artwork passes C2 intake.
    x, y = c("lounge-coffee")
    add("lounge-books", "book_encyclopedia_set_01", x - 0.3, y, B + it["lounge-coffee"]["h"], label="books")
    plant("lounge-plant", "potted_plant_01", 4.2, -24.35, B, "lounge",
          label="Ficus lyrata look-alike proxy beside street window; measured asset 0.587 x 0.634 m footprint")
    x, y = c("living-coffee")
    plant("living-plant-table", "potted_plant_04", x + 0.3, y, B + it["living-coffee"]["h"], "living",
        support_id="living-coffee",
        label="Haworthiopsis attenuata potted table plant, 0.168 x 0.185 m footprint, 0.267 m tall")
    plant("living-plant", "potted_plant_02", 22.1, -24.25, B, "living", label="Syngonium podophyllum look-alike proxy by the garden door")
    # Client round 2: the lit glass-door cabinets are for book display. Every shelf (tops at 0.102 plinth, then
    # 0.442/0.842/1.242/1.642 m, villa_furniture_detail._glass_bookcase) holds book sets 0.55 m wide, 0.24 m tall
    # (measured bounds_m), alternating full and half rows so the display reads curated, not stocked.
    n = 0
    for cab, full, half in (("library-cabinet-left", (0.05, 0.62), (0.30,)),
                            ("library-cabinet-right", (0.05, 0.90), (0.45,))):
        bk = fp[cab]
        for s, z in enumerate((0.080, 0.442, 0.842, 1.242, 1.642)):
            for dx in (full if s % 2 == 0 else half):
                add("library-books-%d" % n, "book_encyclopedia_set_01", bk[0] + dx, bk[1] + 0.16, B + z,
                    label="books on the library shelves")
                n += 1
    # (the bedside books are gone with the bedside tables, client 2026-11-25: the ledges are 0.25 m deep, bed furniture only)
    # plants where a person would put them (client: "consider if all the added plants are ... reasonable"): the
    # bedroom one moved out of the vanity chair's way into the window corner beside the vanity; the study one out of
    # the new low window into the corner beside the TV unit
    plant("bedroom-plant", "potted_plant_01", fp["pb-vanity"][2] - 0.17, F.clear_rect(lay, "parents-bed")[3] - 0.19, G,   # R3: the head-corner spot it always had (-23.98); the vanity moved 0.90 m away
        "parents-bed", s=0.58,
        label="Ficus lyrata look-alike proxy, 0.341 x 0.367 m footprint, 0.783 m tall")
    plant("study-plant", "potted_plant_01", (fp["study-tv"][0] + fp["study-tv"][2]) / 2,
        fp["study-tv"][3] + 0.45, G, "study-game",
        label="Ficus lyrata look-alike proxy")
    # (the single licensed `throw_pillows_01` prop on the lounge and living sofas is replaced by the client's cushion
    # schedule: per-sofa scatter cushions and a folded throw, built in `build` from chosen.json)
    failures = indoor_plant_violations(out, lay)
    if failures:
        raise ValueError("indoor plant placement: " + "; ".join(failures))
    failures = dressing_overhang_violations(out, lay)
    if failures:
        raise ValueError("dressing overhang: " + "; ".join(failures))
    return out


def dressing_overhang_violations(placed, lay):
    """A prop standing on a furniture top must lie wholly on it. Every prop whose base is at a piece's top height and
    whose measured world box touches that piece's footprint is judged against the footprint: the bedside books once
    hung 0.357 m past the top into the dressing door's opening (docs/lessons/DF.md)."""
    from .villa_landscape import PROP_BOUNDS, prop_world_box
    out = []
    items = F.layout(lay)
    for p in placed:
        if p["asset"] not in PROP_BOUNDS:
            continue
        x0, y0, z0, x1, y1, _ = prop_world_box(p["asset"], p["position"], p["rotation_deg"], p["scale"])
        for it in items:
            fx0, fy0, fx1, fy1 = F.footprint(it)
            if abs(z0 - (LZ[it["level"]] + it["h"])) > 2e-3 or x1 <= fx0 or x0 >= fx1 or y1 <= fy0 or y0 >= fy1:
                continue
            over = max(fx0 - x0, fy0 - y0, x1 - fx1, y1 - fy1)
            if over > 1e-3:
                out.append("%s overhangs %s by %.3f m" % (p["id"], it["id"], over))
    return out


def indoor_plant_violations(placed, lay, scene=None):
    """Early scene guard for pot, support and seating-to-TV view corridor."""
    items = F.layout(lay)
    by_room = {}
    for item in items:
        by_room.setdefault(item["room"], []).append(item)
    failures = []
    by_id = {item["id"]: item for item in items}
    for p in placed:
        if not p.get("indoor_plant") and "plant" not in p["asset"] and "pachira" not in p["asset"]:
            continue
        pid, x, y, z = p["id"], *p["position"]
        bounds = MANIFEST_BOUNDS.get(p["asset"])
        if p.get("container") != "integrated-pot" or not p["asset"].startswith("potted_plant_"):
            failures.append(pid + " lacks a measured integrated pot")
        if bounds is None:
            failures.append(pid + " has no measured asset bounds")
            continue
        support_id = p.get("support_id")
        room = lay["rooms"].get(p.get("room"), {})
        if scene is not None:
            from .support_mounting import plant_support_findings
            failures.extend(plant_support_findings(scene, [p]))
            support_z = z  # support was independently checked against the scene
        elif p.get('mounting'):
            failures.append(pid + ': scene geometry required to check migrated plant support')
            support_z = z
        elif support_id == "finished-floor":
            support_z = LZ.get(room.get("level"), float("inf"))
        elif support_id in by_id:
            item = by_id[support_id]
            support_z = LZ[item["level"]] + item["h"]
            foot = F.footprint(item)
            if not (foot[0] <= x <= foot[2] and foot[1] <= y <= foot[3]):
                failures.append(pid + " is outside its named furniture support")
        else:
            support_z = float("inf")
        if abs(z - support_z) > 0.001:
            failures.append(pid + " base is below or above its finished support")
        if p.get("room") not in by_room:
            failures.append(pid + " has no room")
            continue
        half_w = (bounds["max"][0] - bounds["min"][0]) * p["scale"] / 2
        half_d = (bounds["max"][2] - bounds["min"][2]) * p["scale"] / 2
        room_items = by_room[p["room"]]
        seats = [F.footprint(i) for i in room_items if i["type"].startswith("sofa")]
        televisions = [F.footprint(i) for i in room_items if i["type"] == "tv_unit"]
        for seat in seats:
            for tv in televisions:
                seat_y = (seat[1] + seat[3]) / 2
                tv_y = (tv[1] + tv[3]) / 2
                low_y, high_y = min(seat_y, tv_y), max(seat_y, tv_y)
                if abs(tv_y - seat_y) < 0.1 or y + half_d < low_y or y - half_d > high_y:
                    continue
                ys = (max(low_y, y - half_d), min(high_y, y + half_d))
                edges = [(seat[0] + (yy - seat_y) / (tv_y - seat_y) * (tv[0] - seat[0]),
                          seat[2] + (yy - seat_y) / (tv_y - seat_y) * (tv[2] - seat[2])) for yy in ys]
                if x + half_w > min(min(pair) for pair in edges) and \
                        x - half_w < max(max(pair) for pair in edges):
                    failures.append(pid + " blocks a seating-to-TV corridor")
                    break
    return failures


# ------------------------------------------------------------------ views
EXPOSURE = {  # PRE-REGISTERED (2026-09-27) before the first render; incident metering EV = log2(E * 100 / 250)
    "day": {"ev100": 8.0, "white_balance_k": 5500},          # interiors lit by daylight, ~100-600 lx
    "evening": {"ev100": 6.0, "white_balance_k": 3000},      # ADR-0013: lamps 3000 K      # interiors at dusk by their own light, ~100-300 lx
    "exterior-dusk": {"ev100": 4.0, "white_balance_k": 4300},
    # exteriors by day: their own locked state (draft finals: v19 on the interiors' day lock was blown out)
    "exterior-day": {"ev100": 14.0, "white_balance_k": 5500},
}


def VIEWS(lay=None, resolve=True):
    from .sanitary_relocation import input_revision
    with input_revision(False):
        return _VIEWS(lay,resolve)


def _VIEWS(lay=None, resolve=True):
    """Client view set, with level cameras at 1.35 m standing eye height (1.20 m seated).

    Check the authored garden and cross-room directions with scripts/villa_render_views.py.
    """
    B, G = LZ["B"], LZ["GF"]
    day = "2026-10-15T10:30:00+03:00"
    dusk = "2026-10-15T18:35:00+03:00"
    V = []

    def v(vid, title, state, pos, tgt, lens, subjects, when=None, layers=None, dimmers=None, shift_y=0.0,
          room=None, final_only=False, seated=False, exposure=None):
        V.append({"id": vid, "title": title, "state": state, "when": when or (day if state == "day" else dusk),
                  "camera": {"position": pos, "target": tgt, "lens_mm": lens, "sensor_mm": 36, "shift_x": 0.0,
                             "shift_y": shift_y},
                  "resolution": [1920, 1280],
                  "layers_on": layers if layers is not None else (["ambient", "task", "accent", "decorative"]
                                                                  if state != "day" else []),
                  "dimmers": dict(dimmers) if dimmers is not None else {},
                  "exposure": exposure if exposure is not None else (state if state in EXPOSURE else "day"),
                  "subjects": subjects, "samples": 1024, "room": room, "final_only": final_only,
                  "seated": seated})

    # Interior views are declared by INTENT (room + subjects); `render_views.choose` finds where a photographer
    # stands and aims (client 2026-09-27: some hand-typed cameras "are looking at the wrong direction and
    # uninformative"). Exteriors and the stair keep authored cameras. `final_only` views are skipped in review drafts
    # (client: "choose their locations, so we can generate them later ... not waste time producing them every time").
    # RF defect 3: the day-lit basement views ran ambient at a hand-typed 0.5 while the lighting design's own Day scene
    # for the basement open plan is ambient 1.0 / accent 0.5 (villa_lighting.SCENES["B-open"]["Day"]); read it, so the
    # rendered state is the designed one (v03 street lounge was a 0.145 median under the group exposure).
    _B_DAY = VL.SCENES["B-open"]["Day"]
    BASEMENT_DAY = dict(layers=["ambient", "accent"],
                        dimmers={"ambient": _B_DAY["*ambient"], "accent": _B_DAY["*accent"]})  # stated in captions
    I = None                                                   # chosen camera
    v("v01-kitchen-garden", "Kitchen island to the garden", "day", I, I, 24, ["k-island", "dining-table"],
      room="kitchen", **BASEMENT_DAY)
    v("v02-garden-living", "Garden living", "day", I, I, 24, ["living-sofa", "library-daybed"], room="living",
      **BASEMENT_DAY)
    V[-1]["caption_notes"] = ['South garden through the living openings: timber pergola with Petrea and star jasmine, planted sculptural Pittosporum/Mona Lavender bowl and family bench and two lounge chairs; boundary loquat espalier and dense ground beds. Young frangipani remains in the lawn, offset from centre for a clear door route. The interior camera prioritises the library; lower sofa parts are out of frame. Exterior features are partly screened through the left opening.']
    v("v03-street-lounge", "Street lounge", "day", I, I, 24, ["lounge-sofa", "lounge-tv"], room="lounge",
      **BASEMENT_DAY)
    v("v04-study-deck", "GF study: desks at the windows", "day", I, I, 24, ["study-desk", "study-adult-desk"],
      room="study-game")
    v("v05-parents-bedroom", "Parents' bedroom", "evening", I, I, 24, ["pb-bed"], room="parents-bed",
      dimmers={"ambient": 0.3, "accent": 0.4, "task": 0.5})
    v("v06-kids-room", "Kids' room A", "day", I, I, 24, ["ka-loft-1", "ka-desk-1"], room="kids-a")
    v("v07-terrace-dusk", "South garden pergola and retained frangipani at dusk", "exterior-dusk", [28.1, -20.81, B + 1.35], [25.6363, -25.1509, B + 1.35],
      24, ["landscape-tree-south", "living-sofa"], shift_y=0.073, layers=["ambient", "task", "accent", "decorative"],
      dimmers={"ambient": 0.5, "task": 0.4})
    V[-1]["caption_notes"] = ['South garden at dusk: timber pergola with Petrea and star jasmine, planted bowl, outdoor two-seat bench and two lounge chairs, loquat espalier and dense low beds; artificial lawn and stepping routes retained. Young frangipani remains offset from centre for a clear door route; it screens much of the new roof and bowl.']
    V[-1]['caption_notes'].append('Specified dusk sky produces a faithful cool cast; the saved whole-set exposure clips part of that sky. Neither white balance nor exposure is compensated for this view.')
    V[-1]['presentation_retired'] = True
    V[-1]['presentation_decision'] = ('Lead decision 2026-10-07: retire from review/final presentation. '
        'Highlight clipping 4.456%; 89.87% of sampled clipped rays miss all geometry (specified dusk sky). '
        'Best cameras retain 3.9-4.1% clipping with frangipani framed, above the unchanged 3% limit; '
        'the dusk cool cast is faithful. Keep QA, exposure and sky unchanged. '
        'South garden presentation: v19, v40 and v41-south-garden-terrace.')
    v("v08-cinema", "Cinema: seating and screen", "evening", I, I, 24, ["cinema-sofa", "cinema-tv"], room="cinema")
    v("v09-dining-evening", "Dining and island at night", "evening", I, I, 24, ["dining-table", "k-island"],
      room="dining", dimmers={"ambient": 0.35, "task": 0.5})
    v("v10-living-evening", "Garden living at night: cove and library", "evening", I, I, 24,
      ["library-daybed", "living-sofa"], room="living", dimmers={"ambient": 0.25, "task": 0.5})
    V[-1]["caption_notes"] = ['South garden beyond the living openings at night: pergola climbers, planted Pittosporum/Mona Lavender bowl with a bench and two lounge chairs, loquat espalier and dense boundary foliage. Young frangipani remains offset from centre for a clear door route. The interior camera prioritises the cove and library; lower sofa parts are out of frame. Garden features are partly screened through the left opening.']
    # the definition now states what has always been rendered (and was approved): 24 mm, level, shift 0.12 -- the
    # authored 14 mm / 0.30 / tilted target were silently overridden by the camera pass until 2026-09-29
    v("v11-stair-void", "The stair up to the globe cluster in the void", "evening", [10.45, -27.95, B + 1.35],
      [5.8, -27.95, B + 1.35], 24, ["stair-gf", "stair-b"], shift_y=0.12)
    v("v12-ensuite", "Parents' ensuite", "evening", I, I, 24, ["pe-bath", "pe-basin"], room="parents-ensuite",
      dimmers={"ambient": 0.5})
    v("v13-kids-b", "Kids' room B at bedtime", "evening", I, I, 24, ["kb-bed", "kb-desk"], room="kids-b")
    # client: "Did we render pictures for parent's bathroom, family bathroom, guest bathroom, dirt kitchen"
    # bathrooms are used with their lights on, day or night; stated in the caption like the basement by day
    BATH_DAY = dict(layers=["ambient", "task", "accent"], dimmers={})
    v("v15-family-bath", "Family bathroom", "day", I, I, 24, ["fb-basin", "fb-shower"], room="family-bath",
      **BATH_DAY)
    V[-1]["caption_notes"] = ["Basin and shower view. The client-selected east-wall WC is shown separately in v35-family-bath-wc."]
    v('v35-family-bath-wc','Family bathroom east-wall WC','day',I,I,24,['fb-wc'],room='family-bath',
      final_only=True,**BATH_DAY)
    V[-1]['caption_notes']=['Wall-hung WC on east finished marble wall; services coordination pending.']
    v("v16-guest-wc", "Guest bathroom", "evening", I, I, 24,
      ["gwc-shower", "detail-gwc-rain-head", "detail-gwc-hand-shower"], room="guest-wc")
    v("v17-dirty-kitchen", "Dirty kitchen and laundry", "day", I, I, 24, ["dk-run", "dk-appliance-bank"], room="dirty-kitchen",
      **BASEMENT_DAY)
    # the rest of the ten more, for the final set (v15-v17 above are three of them)
    # a street elevation needs the site frontage modelled (from the street only the boundary wall showed, from the
    # front yard only the ramp enclosure): deferred; the study's other side instead
    v("v18-study-evening", "Study at night: sofa and TV from the desks", "evening", I, I, 24,
      ["study-sofa", "study-tv"], room="study-game", final_only=True, dimmers={"ambient": 0.4, "task": 0.6})
    v("v19-garden-facade", "South Garden pergola, lawn and retained frangipani by day", "day", [28.30, -20.95, B + 1.35], [25.724809625449726, -25.23583650351056, B + 1.35], 24,
      ["landscape-tree-south", "living-sofa"], final_only=True, shift_y=0.07452903963658022, exposure="exterior-day")
    V[-1]["caption_notes"] = ['South Garden facade, timber pergola, planted bowl and lounge chairs, loquat espalier and dense low boundary beds; lawn and stepping approach retained. Young frangipani stays offset from centre for a clear door route. The retained tree screens much of the new roof and bowl. The living-room sofa is partly screened through glazing and planting.']
    V[-1]['require_full_subject_frame']=True
    V[-1]['caption_notes'].append('Camera aim rotated two degrees toward the open garden: the far-right upper-floor panes previously sampled mostly blank ceiling/interior wall and facade at grazing angle. They are now an incidental edge, while the actual frangipani and living sofa stay wholly framed.')
    v("v20-kitchen-run", "Kitchen run and island at night", "evening", I, I, 24, ["k-run", "k-island"],
      room="kitchen", final_only=True, dimmers={"ambient": 0.4, "task": 0.8})
    v("v21-lounge-evening", "Street lounge at night", "evening", I, I, 24, ["lounge-sofa", "lounge-tv"],
      room="lounge", final_only=True, dimmers={"ambient": 0.3, "accent": 0.6})
    v("v22-parents-day", "Parents' bedroom by day", "day", I, I, 24, ["pb-bed", "pb-vanity"], room="parents-bed",
      final_only=True)
    # a windowless corridor is used with its lights on (first final, lights off by day: black)
    v("v23-gf-gallery", "Ground-floor corridor to the stair void", "day", [19.1, -28.02, G + 1.35],
      [8.9, -28.02, G + 1.35], 24, [], final_only=True, layers=["ambient", "accent"], dimmers={},
      exposure="evening")                      # lit by its lamps only: the lamp white balance, as a photographer would
    # the garden-level entrance gave no informative frame (a door leaf and a cabinet); the bar alcove instead
    v("v24-bar-alcove", "Library and daybed nook at night", "evening", I, I, 24, ["library-cabinet-left", "library-daybed", "library-cabinet-right"], room="living",
      final_only=True, dimmers={"ambient": 0.3, "accent": 0.8})
    # Client additions, 2026-09-29. Garden overlooks and views through several rooms have explicit standing points;
    # the single-room views below are placed by intent using render_views.choose.
    v("v25-top-garden-gate", "Top garden from the street gate", "day", [4.4, -21.7, G + 1.35],
      [12.4, -22.0, G + 1.35], 24, ["landscape-top-bench", "landscape-top-trough", "landscape-top-deck-east", "landscape-top-roof"],
      final_only=True, exposure="exterior-day")
    V[-1]["caption_notes"] = ["Top benches on slabs, low steel troughs with rosemary/aloe drifts and central artificial turf; paved study-to-gate approach. trough colour: dark bronze, pending client confirmation. No potted shade tree: no verified top species fits."]
    # G3 view looks along the fixed top-garden planting from the ramp approach.
    v("v26-top-garden-east", "Top garden east troughs and benches", "day", [6.95, -23.20, G + 1.35],
      [13.4, -21.8, G + 1.35], 24, ["landscape-top-bench", "landscape-top-trough", "landscape-top-deck-east", "landscape-top-roof"],
      shift_y=-0.10, final_only=True, exposure="exterior-day")
    V[-1]["caption_notes"] = ["Top benches and slim east/west steel troughs planted in rosemary/aloe drifts. trough colour: dark bronze, pending client confirmation; authored appearance ASSUMED. Waterproofing, nursery roots, Egyptian-sun weathering and loaded weight UNVERIFIED."]
    # Legacy identifier retained; this is now a level whole-court view.
    # Declare all former planting subjects plus the omitted garden context.
    v("v27-east-yard-above", "East court: beds, jasmine trellis and stepping route from the dirty kitchen", "day", [15.2, -22.5, B + 1.35],
      [20.063115159606923, -21.33805725424988, B + 1.35], 24,
      ["landscape-east-back", "landscape-east-mid", "landscape-east-front",
       "landscape-bed-east", "landscape-trellis-east", "landscape-climber-east", "landscape-stone-living-east"],
      shift_y=-0.1199636541821582, final_only=True, exposure="exterior-day")
    V[-1]['require_full_subject_frame']=True
    V[-1]['standing_room']='dirty-kitchen'
    V[-1]['visibility_targets']=["landscape-east-back-01","landscape-east-mid-01","landscape-east-front-01"]
    V[-1]['caption_notes']=["Level east-court view from the dirty kitchen, 24 mm and 1.35 m eye above its floor. The legacy above-view identifier is retained only for delivery continuity. Part-shade planting, complete star-jasmine trellis and living stepping approach form one court; the foreground dining approach is secondary and may be cropped by the frame. The closer window standing point clears the kitchen counter and retains the original three required planting sightlines. Young authored planting ASSUMED; nursery, roots, drainage and photographic likeness UNVERIFIED. All original planting groups remain framing subjects. Open-court candidates that framed this context came within 1 m of fixed door planting; supported roof alternatives met crop, foliage-proximity or foreground-frame constraints. No design content moved."]
    # G2f: translate the standing point within the original kitchen-side space
    # so its foreground glazing mullion stays outside the image's middle third.
    v("v28-east-yard-below", "East yard at basement level", "day", [14.2, -21.6, B + 1.35],
      [19.0, -21.8, B + 1.35], 24, ["landscape-bed-east", "landscape-trellis-east"],
      shift_y=-.065, final_only=True, exposure="exterior-day")
    V[-1]["standing_room"] = "dirty-kitchen"
    V[-1]["caption_notes"] = ["East yard at basement level, from the dirty kitchen: part-shade three-layer Pittosporum/Fatsia/Aspidistra/Mona Lavender bed, star jasmine on an open timber trellis and retained terracotta-red glazed door pots."]
    v("v36-north-garden", "North garden — shade planting from open sky", "day",
      [1.75, -26.20, B + 1.35], [.55, -27.70, B + 1.35], 24,
      ["landscape-north-back-00", "landscape-north-mid-00", "landscape-north-front-00", "landscape-north-edge-00"],
      shift_y=-.31, final_only=True, exposure="exterior-day")
    V[-1]["caption_notes"] = ["North garden: open-sky standing camera, showing the left Fatsia/Aspidistra/spider-plant/mondo grouping in ground-level soil. Presentation companions v37, v39 and the G4d evening view show the accent planting and hanging retreat. Bistro and lounge pots removed per client 2026-10-06. Hanging retreat under the GF balcony shown in companion v39: client decision 2026-10-06; structural check pending. Authored botanical appearances ASSUMED; Egypt nursery performance UNVERIFIED."]
    V[-1]["require_full_subject_frame"] = True
    V[-1]["caption_notes"].append(
        "Shaded courtyard by client preference. All design lamps are off. The pre-registered dominant-light group exposure "
        "is reported; dark foliage and soil may lose detail. Read the measured exposure cohort and image QA "
        "in render_evidence; a crushed-shadow failure remains a presentation limitation, not an approved exemption.")
    v("v37-north-garden-lounge", "North garden — grape ivy and foliage accent through the lounge", "day",
      [4.00, -27.40, B + 1.35], [.4781496760738273, -24.3252447282807, B + 1.35], 24,
      ["landscape-trellis-north", "landscape-climber-north", "landscape-north-rhapis-accent", "landscape-north-feature-stone", "landscape-north-back-02"],
      shift_y=-.14415908053594262, final_only=True, exposure="exterior-day")
    V[-1]["standing_room"] = "lounge"
    V[-1]["visibility_targets"] = ["landscape-north-feature-stone", "landscape-north-rhapis-accent", "landscape-north-back-02"]
    V[-1]["visibility_basis"] = "ASSUMED majority of 13 actual target rays must first hit each named feature; partial foreground foliage is allowed; independent preview required"
    V[-1]['visibility_allowances'] = {'landscape-north-feature-stone': {
        'view_id': 'v37-north-garden-lounge', 'samples': 13, 'minimum_visible_rays': 6,
        'reason': 'feature stone partly screened by the approved denser lady palm (G4e); minimum visible feature rays 6 of 13 for this subject only (lead decision 2026-10-08)'}}
    V[-1]["caption_notes"] = ["North garden from the lounge, restored to the retained pre-G4e camera: open timber trellis with young Cissus alata, one Rhapis clump and an ASSUMED natural feature stone; Fatsia beside the hanging retreat. The feature stone is partly screened by the approved denser lady palm (G4e); minimum visible feature rays 6 of 13 for this subject only (lead decision 2026-10-08). Thin training leaves the frame partly visible; target coverage about 35%. Climber light applicability PARTIAL; winter-night and Egypt performance UNVERIFIED. Bistro and raised containers removed per client 2026-10-06. Companion v36 shows the layered floor bed; v39 and the G4d evening view show the hanging retreat."]
    v("v38-north-garden-floor-bed", "North garden — floor-bed extent through the lounge", "day",
      [4.10, -25.00, B + 1.35], [1.60, -27.70, B + 1.35], 24,
      ["landscape-bed-north", "landscape-north-back-00", "landscape-north-back-01", "landscape-north-mid-00", "landscape-north-mid-01", "landscape-north-front", "landscape-north-edge"],
      shift_y=-.18, final_only=True, exposure="exterior-day")
    V[-1]["standing_room"] = "lounge"
    V[-1]["caption_notes"] = ["North garden through the lounge: overall main ground-level bed extent and retained shade drifts; the third Fatsia and Aspidistra now frame the hanging retreat in the accent and rear beds; its near corner is partly screened by the existing lounge window frame. Slim edging, visible soil and mineral gravel paths; no raised containers or bistro. Companion v36 stands in open sky and v37 shows the grape-ivy trellis, Rhapis accent and feature stone. Authored young/pruned forms ASSUMED; nursery, winter, roots and slab drainage UNVERIFIED."]
    V[-1]['presentation_retired'] = True
    V[-1]['presentation_decision'] = ('Lead decision 2026-10-07: retire from review/final presentation. '
        'After G4d, midtone median 0.21 is below 0.30 at the set-locked daylight exposure; '
        'lower-ground framing worsens it to 0.19. The deep-shade court is faithful. '
        'North garden presentation: v36, v37, v39 and the G4d evening view. Exposure stays unchanged.')
    # These three just-declared views share the same evidence scope, whatever
    # their identifiers or individual descriptions. This is no likeness claim.
    for north_view in V[-3:]:
        north_view["caption_notes"].append("Authored botanical appearances ASSUMED; photographic likeness, procurement and Egypt nursery performance UNVERIFIED.")
    v("v39-north-garden-hanging-retreat", "North garden — balcony hanging retreat", "day",
      [1.75, -26.20, B + 1.35], [2.40, -24.77, B + 1.35], 24,
      ["landscape-north-swing-basket", "landscape-north-swing-cushions"],
      shift_y=-.27, final_only=True, exposure="exterior-day")
    V[-1]["caption_notes"] = ["North garden: procedural egg basket without stand, suspended by rope from the actual GF balcony soffit. Client decision 2026-10-06; structural check pending. Plate and upper rope extend above this level-eye basket view; isolated preview records the complete suspension. Seat faces into the Fatsia/Rhapis/stone/grape-ivy planting; Aspidistra behind. Chair appearance ASSUMED look-alike-proxy, no manufacturer identity. Balcony dynamic-load capacity and anchor specification UNVERIFIED (structural engineer); chair rated load UNVERIFIED (manufacturer). Authored botanical appearances ASSUMED; photographic likeness, procurement and Egypt nursery performance UNVERIFIED."]
    # v29: RV.choose in stair-b put the camera at x=9.577 and the stair treads blocked both storage modules
    # despite their plan footprints falling inside the lens wedge. Stand northwest of the stair flight in the
    # lounge and aim at the joinery fronts; 16 mm holds both separate modules from this clear point.
    v("v29-under-stair-store", "Under-stair storage from the lounge", "day", [5.2, -25.9, B + 1.35],
      [5.55, -28.4, B + 1.35], 24, ["stair-flight-store", "stair-landing-store"],
      final_only=True, **BASEMENT_DAY)
    V[-1]["caption_notes"] = ["24 mm view from the lounge. Telescoping sliding fronts retracted into "
                              "the side pockets; each open bay has an ASSUMED internal LED strip. "
                              "Dressing inside: vacuum, suitcase, seasonal boxes and folded linens (ASSUMED)."]
    V[-1]["caption_notes"].append(
        "Storage cavities are shown at their reported dominant-light group exposure, with ambient at 50 percent and "
        "accent at full output. Their dark interiors lose legibility at that lock. Historical separately "
        "metered brightness is not a like-for-like design comparison. Read measured exposure and image QA "
        "in render_evidence; any crushed-shadow failure remains unresolved.")
    # v30 rendered black (round 4): the store has no window, but the view used the shared day exposure (~100-600
    # lx assumed) with only DL-store-ramp-01 dimmed to 50 %. Made an interior presentation instead: evening
    # exposure (ADR-0013, lamp white balance) with ambient at full brightness, the store's only layer.
    v("v30-under-ramp-store", "Under-ramp store shelving", "evening", I, I, 24,
      ["store-shelves"], room="store-ramp", final_only=True, layers=["task"], dimmers={"task": 1.0})
    V[-1]["caption_notes"] = ["Store has no window; shown with three ASSUMED opal LED battens, one over each bay; "
                              "IES Lighting Handbook 10th ed. Table 33.2 frequent-use storage card: 50 lx "
                              "maintained floor average.",
                              "Shelves step below the 1.45 to 2.0 m ramp soffit; labelled boxes, suitcases and "
                              "tool cases are dressing (ASSUMED). The bike bay stays clear at floor level."]
    v("v31-dressing-hers", "Dressing: her section", "evening", I, I, 24,
      ["pd-hang-1"], room="parents-dressing", dimmers={"ambient": 0.6})
    V[-1]["caption_notes"] = ["Her hanging section; the matching duplicate v14 camera has been retired. "
                              "His double-height hanging section is shown separately in v32."]
    # The chosen east-end camera filled v32 with an empty shelf and concealed the double-hang rail behind
    # the wardrobe's side panels. Stand in the clear aisle opposite his hanging module and include the
    # adjacent trouser shelves; a level 16 mm frame with upward shift holds both rail levels.
    v("v32-dressing-his", "Dressing: his section", "evening", [20.15, -27.55, G + 1.35],
      [20.15, -28.50, G + 1.35], 16,
      ["dress-his-double-hang-0", "dress-his-trousers-pullout-1"],
      final_only=True, dimmers={"ambient": 0.6}, shift_y=0.10)
    V[-1]["camera"]["lens_reason"] = "level wide lens and upward shift hold upper and lower hanging rails from the clear aisle"
    v("v33-basement-north-south", "Basement open space, north to south", "day", [20.3, -23.9, B + 1.35],
      [20.3, -28.5, B + 1.35], 24, ["living-sofa", "library-daybed"], final_only=True, **BASEMENT_DAY)
    v("v34-basement-south-north", "Basement open space, south to north", "day", [17.8, -28.9, B + 1.35],
      [19.85, -27.2, B + 1.35], 24, ["living-sofa"], final_only=True, **BASEMENT_DAY)
    v("v40-south-garden-espalier", "South garden: sunny-wall loquat espalier", "day",
      [22.0,-21.8,B+1.35], [25.70004389144623,-20.829635934571048,B+1.35], 24,
      ["landscape-g6-loquat-plant"], shift_y=.0011362253635164576,
      final_only=True, exposure="exterior-day")
    V[-1]["visibility_targets"]=["landscape-g6-loquat-plant"]
    V[-1]["require_full_subject_frame"]=True
    V[-1]["caption_camera_garden"]=True
    V[-1]["caption_notes"]=["South garden loquat espalier on the east boundary, seen from the east-yard approach. The complete densely veined real plant is framed at 24 mm in an oblique detail; wall wires and low soil bed remain physical. This fulfils the loquat part of the G6b view split. Companion v41-south-garden-terrace presents both climbers, the centrepiece and seating, with natural lower rear-chair screening disclosed."]
    v('v41-south-garden-terrace', 'South garden terrace: pergola, climbers, centrepiece and seating', 'day',
      [22.8, -21.6, B + 1.35], [25.570816153166287, -25.76204010616822, B + 1.35], 24,
      ['landscape-g6-pergola', 'landscape-g6-petrea-roof', 'landscape-g6-jasmine-roof',
       'landscape-g6-centrepiece', 'landscape-g6-seating'],
      shift_y=0.025046575578505634, final_only=True, exposure='exterior-day')
    V[-1]['require_full_subject_frame'] = True
    V[-1]['caption_camera_garden'] = True
    V[-1]['visibility_targets'] = ['landscape-g6-centrepiece-dome', 'landscape-g6-seating-bench',
        'landscape-g6-seating-chair-0', 'landscape-g6-seating-chair-1',
        'landscape-g6-petrea-roof', 'landscape-g6-jasmine-roof']
    V[-1]['visibility_allowances'] = {'landscape-g6-seating-chair-1': {
        'view_id': 'v41-south-garden-terrace', 'minimum_visible_rays': 6, 'samples': 13,
        'reason': 'rear chair lower parts naturally screened by the centrepiece bowl and planting; seat and back visible; minimum visible feature rays 6 of 13 for this subject only (lead decision 2026-10-07)'}}
    V[-1]['presentation_decision'] = ('Lead decision 2026-10-07: integrate the independently reviewed final candidate; '
        'turned 20 degrees away from the house, right wall band approximately 3%. '
        'Approved caption and natural rear-chair screening; all other subjects retain 7 of 13 rays.')
    V[-1]['caption_notes'] = ['South terrace from the open east-yard approach: timber pergola with Petrea and star jasmine, planted centrepiece, bench and two lounge chairs. Bench and lower rear-chair parts are naturally screened by the centrepiece. The retained frangipani canopy is incidental; the house is a thin right edge. Authored botanical/furniture appearances and pergola dimensions are assumed; structure, roots and procurement remain unverified.']
    # Botanical appearance/procurement scope is shared by every G6 caption.
    for garden_view in V:
        if garden_view["id"].startswith(("v02-", "v07-", "v10-", "v19-", "v27-", "v28-", "v40-")):
            garden_view.setdefault("caption_notes", []).append(
                "Client/lead decisions 2026-10-06. Procedural botanical and furniture appearances ASSUMED look-alike proxies; photographic likeness, procurement and Egypt nursery performance UNVERIFIED. Bowl is the client-approved no-pots exception. Pergola dimensions and climber cover ASSUMED; structural footings, both beam cantilevers, roots and drainage UNVERIFIED.")
    V.append(garden_g4d.evening_view())
    if GARDEN_SOURCE == "ldb":          # lane GI: the key garden views of the decided garden (living door, dining with the fire pit, north court pond)
        from ..landscape.build import production as PRD
        V.extend(PRD.key_views(V))
    if not resolve:
        return V
    # The old shared BASEMENT_DAY dictionary made v29's full accent setting leak into six other views, whose
    # captions state 50 %. Only v29 changes, on its own copy; the others keep their declared (captioned) 0.5.
    for view in V:
        if view["id"] == "v29-under-stair-store":
            override(view, "dimmers", dict(view["dimmers"], accent=1.0),
                     "under-stair storage accent strip is shown at full output")
    # ADR-0013 part 8: 24 mm, a LEVEL camera at eye height 1.35 m (1.20 m seated), lens shift not tilt
    from . import render_views as RV
    sp_ = RS.build(lay)
    # floor-standing props (plants) as 0.5 m pieces, per storey, for the chooser's looming and clearance tests
    floor_props = [(pr["position"][0] - 0.25, pr["position"][1] - 0.25, pr["position"][0] + 0.25,
                    pr["position"][1] + 0.25, "B" if pr["position"][2] < -0.5 else "GF") for pr in props(lay)
                   if any(abs(pr["position"][2] - z_) < 0.02 for z_ in LZ.values())]
    for x in V:
        c = x["camera"]
        if x["state"] == "exterior-dusk" or x["id"] in ("v18-street-facade", "v19-garden-facade", "v41-south-garden-terrace") or \
                x["id"].startswith(("v25-", "v26-", "v27-", "v28-", "v33-", "v34-", "v36-", "v37-", "v38-")):
            continue
        room = x.get("room")
        lvz = LZ[lay["rooms"][room]["level"]] if room else (LZ["B"] if c["position"][2] < -0.1 else LZ["GF"])
        eye = 1.20 if x.get("seated") else 1.35
        if room:
            got = RV.choose(lay, room, x["subjects"], lens_mm=24, sensor_mm=c["sensor_mm"], sp=sp_,
                            eye_m=eye, extra=floor_props)
            if not got["subjects_in_frame"]:
                # client 2026-09-27: where 24 mm cannot hold the room's subjects from any standing point, 16 mm
                got16 = RV.choose(lay, room, x["subjects"], lens_mm=16, sensor_mm=c["sensor_mm"], sp=sp_,
                                  eye_m=eye, extra=floor_props)
                if not got16["subjects_in_frame"]:
                    raise ValueError("%s: even 16 mm cannot hold %s" % (x["id"], x["subjects"]))
                override(c, "lens_mm", 16, "room subjects require the chosen 16 mm frame")
                # Record every measured constraint, not a view-id-specific
                # guess at which constraint forced the wider lens.
                c["lens_basis"] = {
                    "at_24_mm": {**got["framing"], "position": got["position"], "target": got["target"],
                                 "framed_candidates": got["framed_candidates"],
                                 "search_step_m": got["search_step_m"]},
                    "at_16_mm": {**got16["framing"], "position": got16["position"], "target": got16["target"],
                                 "framed_candidates": got16["framed_candidates"],
                                 "search_step_m": got16["search_step_m"]}}
                x.setdefault("caption_notes", []).append(
                    "Lens 16 mm: no searched standing point holds all subjects at 24 mm. "
                    "At the best 24 mm point, horizontal need %.1f deg / limit %.1f deg; "
                    "vertical need %.1f deg / limit %.1f deg. Wider than the eye." % (
                        got["framing"]["horizontal_need_deg"], got["framing"]["horizontal_limit_deg"],
                        max(got["framing"][key] for key in (
                            "lower_top_need_deg", "upper_fitting_need_deg", "whole_subject_need_deg")),
                        got["framing"]["vertical_limit_deg"]))
                got = got16
            else:
                fill_defaults(c, {"lens_mm": 24})
            override(c, "position", got["position"] + [round(lvz + eye, 3)],
                     "room chooser positions the camera to include declared subjects")
            override(c, "target", got["target"] + [round(lvz + eye, 3)],
                     "room chooser aims the camera at declared subjects")
            override(c, "shift_y", 0.0, "room chooser uses a level camera")
            fill_defaults(c, {"home_room": room})
            inside = lay["rooms"][room]["rect"]
            # strictly inside, as render_views does: a point ON the room's edge stands in a door opening
            c["reframed"] = "doorway" if (RV._in_opening(sp_, lay["rooms"][room]["level"], got["position"][0],
                                                          got["position"][1], room) or
                                          not (inside[0] < got["position"][0] < inside[2] and
                                               inside[1] < got["position"][1] < inside[3])) else "chosen"
            continue
        # authored interior camera (the stair): level at eye height, framed by `frame`
        override(c, "position", c["position"][:2] + [round(lvz + eye, 3)],
                 "camera eye height follows the standing or seated view intent")
        override(c, "target", c["target"][:2] + [c["position"][2]],
                 "camera target is level with eye height")
        # keep the authored lens: forcing 24 mm here silently overrode v29's 16 mm (whose lens_basis needed 43.7 deg)
        fill_defaults(c, {"lens_mm": 24, "shift_y": 0.0})
        fill_defaults(c, {"home_room": next((rid for rid, r in lay["rooms"].items()
                                               if r["level"] == ("B" if lvz < -0.1 else "GF")
                                               and r["rect"][0] <= c["position"][0] <= r["rect"][2]
                                               and r["rect"][1] <= c["position"][1] <= r["rect"][3]), None)})
        pos, tgt, moved, widest = frame(lay, c["position"][:2], c["target"][:2], "B" if lvz < -0.1 else "GF",
                                        x["subjects"], c["sensor_mm"], c["lens_mm"])
        override(c, "position", pos + c["position"][2:], "frame adjusts standing point to include subjects")
        override(c, "target", tgt + c["target"][2:], "frame adjusts aim to include subjects")
        fill_defaults(c, {"reframed": moved})
    # sun per view (laptop side, archpipe.solar)
    from datetime import datetime
    from ..solar import sun_position
    import yaml
    site = yaml.safe_load((ROOT / "spec" / "villa-site.yaml").read_text(encoding="utf-8"))
    from datetime import timezone
    loc = site["location"]
    for x in V:                                   # Egypt summer time (+03:00) is written into each timestamp
        x['sun'] = sun_for_timestamp(x['when'], loc)
    return V


def provenance_inputs(root=None):
    """Return the complete source/data inventory shared by receipts and fixtures."""
    root = Path(root or ROOT).resolve()
    inputs = sorted((root / "src/archpipe").rglob("*.py"))
    inputs += [root / name for name in (
        "ops/workstation/library-manifest.json", "knowledge/garden-palette.json", "knowledge/site-orientation.json",
        "knowledge/c4-final-approvals.json", "knowledge/exposure-group-rule.json", "knowledge/exposure-group-rule-v3.json",
        "knowledge/c3-part-exemptions.json",
        "knowledge/imported-legacy-components.json.gz",
        "knowledge/imported-component-policy.json",
        "knowledge/garment-dimensions.json", "knowledge/garment-mounting-retirements.json",
        "knowledge/garment-part-retirements.json", "knowledge/furniture-stage2.json.gz",
        "knowledge/parents-bed.json.gz",
        "spec/villa-site.yaml", "knowledge/library.json",
        "knowledge/projects/villa-01/brief-requirements.json",
        "knowledge/projects/villa-01/taste.json")]
    if (root / 'knowledge/exposure-groups.json').is_file():
        inputs.append(root / 'knowledge/exposure-groups.json')
    return sorted(inputs, key=lambda p: p.relative_to(root).as_posix())


def source_provenance(root=None):
    """Identify the source and data inputs from which a villa scene is built."""
    import hashlib
    import subprocess
    root = Path(root or ROOT).resolve()
    h = hashlib.sha256()
    for path in provenance_inputs(root):
        name = path.relative_to(root).as_posix().encode("utf-8")
        data = path.read_bytes()  # Missing inputs must fail before a scene can be trusted.
        h.update(len(name).to_bytes(4, "big") + name)
        h.update(len(data).to_bytes(8, "big") + data)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True)
    status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"],
                            cwd=root, capture_output=True, text=True)
    return {"source_hash": h.hexdigest(), "git_head": head.stdout.strip() if head.returncode == 0 else None,
            "git_dirty": bool(status.stdout.strip()) if status.returncode == 0 else None}


def write(path=None, views=None, *, measure_exposure_groups=False):
    before = source_provenance()
    scene = build(views=views)
    from archpipe.exposure_groups import require_record
    group_path = ROOT / 'knowledge/exposure-groups.json'
    if not measure_exposure_groups:
        if not group_path.is_file():
            raise ValueError('Frozen dominant-light measurements required; run --measure-exposure-groups first')
        scene['exposure_group_mode'] = 'dominant-light'
        scene['exposure_groups'] = require_record(EID.without_ids(scene), json.loads(group_path.read_text()))
    from archpipe.villa_render_contract import validate_scene
    errors = validate_scene(EID.without_ids(scene))
    if errors:
        raise ValueError("invalid exported scene: " + "; ".join(errors))
    after = source_provenance()
    if before["source_hash"] != after["source_hash"]:
        raise RuntimeError("Villa scene source changed during build; retry the export")
    scene["provenance"] = after
    path = Path(path or OUT / "scene.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Generate generic photometry
    # only beside this explicitly requested export, never in global OUT.
    for light in scene["lights"]:
        ies = light.get("ies", "")
        if ies.startswith("garden/"):      # lane LG: the garden fittings' own IES (the manufacturer's file for the Iku), written beside the scene
            from archpipe.landscape.build import production as PRD_LG
            PRD_LG.write_ies(light, path.parent / "ies" / ies)
        elif ies.startswith("generic/"):
            kind = Path(ies).stem
            target = path.parent / "ies" / ies
            target.parent.mkdir(parents=True, exist_ok=True)
            record=light.get('fixture_record')
            flux=record['flux_lm'] if light.get('garden_g4d') else VL.KINDS[kind]['lm']
            beam=record['beam_deg'] if light.get('garden_g4d') else VL.KINDS[kind]['beam']
            target.write_text(VL.generic_ies(flux, beam, kind),encoding="utf-8")
    from archpipe.safe_io import save_bytes
    save_bytes(path, json.dumps(scene).encode("utf-8"))
    return path, scene
