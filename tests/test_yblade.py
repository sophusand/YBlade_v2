"""
Tests for YBlade v4 that run without Fusion 360:

    python3 -m unittest discover -s tests -v

The Fusion API is replaced by tests/fake_adsk, which records what would be
built and refuses what Fusion refuses (zero-length lines, repeated spline
points, open outlines). The geometry is checked against the v2 placement of
the sections and against the example QBlade files.
"""
import json
import math
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(HERE, 'fake_adsk'))
sys.path.insert(0, ROOT)

import adsk  # noqa: E402  (the fake one)
import adsk.core  # noqa: E402
import adsk.fusion  # noqa: E402
import YBlade as yb  # noqa: E402

EXAMPLES = os.path.join(ROOT, 'bladeExample', 'Fysik Klubben test blades')
BLD_4812 = os.path.join(EXAMPLES, '4812_TSR5', '4812_TSR5_-_3.bld')
AFL_4812 = os.path.join(EXAMPLES, '4812_TSR5', 'NACA 4812.afl')
AFL_4812_LR = os.path.join(EXAMPLES, '4812_TSR5', 'NACA 4812 LR.afl')
BLD_0012 = os.path.join(EXAMPLES, '0012', '0012_TSR5_-_3.bld')
AFL_0012 = os.path.join(EXAMPLES, '0012', 'NACA 0012.afl')
JSON_EXAMPLE = os.path.join(ROOT, 'bladeExample', 'Combined json', 'NACA4812_TSR5.json')


def naca4(m, p, t, n=40):
    """Selig-ordered NACA 4-digit section with a sharp trailing edge."""
    xs = [0.5 * (1 - math.cos(math.pi * i / (n - 1))) for i in range(n)]
    up, lo = [], []
    for x in xs:
        yt = 5 * t * (0.2969 * math.sqrt(x) - 0.1260 * x - 0.3516 * x ** 2 + 0.2843 * x ** 3 - 0.1036 * x ** 4)
        if p and x < p:
            yc, dy = m / p ** 2 * (2 * p * x - x * x), 2 * m / p ** 2 * (p - x)
        elif p:
            yc, dy = m / (1 - p) ** 2 * ((1 - 2 * p) + 2 * p * x - x * x), 2 * m / (1 - p) ** 2 * (p - x)
        else:
            yc, dy = 0.0, 0.0
        th = math.atan(dy)
        up.append((x - yt * math.sin(th), yc + yt * math.cos(th)))
        lo.append((x + yt * math.sin(th), yc - yt * math.cos(th)))
    return list(reversed(up)) + lo[1:]


def v2_outline(profile, chord, twist, p_axis, first_p_axis):
    """How YBlade v2 placed one section (deduceOffset + profilePoints)."""
    pos = [(x, y) for x, y in profile if y > 0]
    neg = [(x, y) for x, y in profile if y < 0]
    yp = min(pos, key=lambda q: abs(q[0] - first_p_axis))[1]
    yn = min(neg, key=lambda q: abs(q[0] - first_p_axis))[1]
    off = -(yp + yn) / 2 * chord
    t = math.radians(twist)
    out = []
    for x, y in profile:
        px, py = x * chord - chord * p_axis, y * chord + off
        out.append((px * math.cos(t) - py * math.sin(t), px * math.sin(t) + py * math.cos(t)))
    return out


class ReadingFiles(unittest.TestCase):
    def test_qblade_example_skips_circular_root(self):
        stations, notes = yb.read_bld(BLD_4812)
        self.assertEqual(len(stations), 18)                 # 20 rows, 2 circular
        self.assertAlmostEqual(stations[0].pos, 9.158)      # cm
        self.assertAlmostEqual(stations[0].chord, 7.330)
        self.assertAlmostEqual(stations[0].p_axis, 0.296)
        self.assertTrue(any('circular' in n for n in notes))

    def test_units_override(self):
        stations, _ = yb.read_bld(BLD_4812, 'millimeter')
        self.assertAlmostEqual(stations[0].pos, 0.09158 * 0.1)

    def test_afl_selig(self):
        pts = yb.read_afl(AFL_4812_LR)
        self.assertEqual(pts[0], (1.0, 0.0))
        self.assertEqual(pts[-1], (1.0, 0.0))

    def test_afl_lednicer_matches_selig(self):
        selig = naca4(0.04, 0.4, 0.12)
        n = (len(selig) + 1) // 2
        upper = list(reversed(selig[:n]))
        lower = selig[n - 1:]
        text = ['NACA 4412 (Lednicer)', f'{len(upper)}. {len(lower)}.', '']
        text += [f'{x} {y}' for x, y in upper] + [''] + [f'{x} {y}' for x, y in lower]
        self.assertEqual(yb.parse_afl_lines(text), selig)

    def test_json_with_own_outlines_and_units(self):
        rows = []
        for i, t in enumerate((0.18, 0.15, 0.12, 0.10)):
            rows.append({'pos': 50 + 100 * i, 'chord': 80 - 10 * i, 'twist': 30 - 8 * i,
                         'p_axis': 0.25, 'points': naca4(0.04, 0.4, t)})
        blade = yb.parse_json({'meta': {'units': 'Millimeter', 'name': 'test'}, 'blade': rows})
        self.assertIsNone(blade.outline)
        self.assertAlmostEqual(blade.stations[1].pos, 15.0)
        self.assertAlmostEqual(blade.stations[1].chord, 7.0)
        self.assertTrue(any('own section outline' in n for n in blade.notes))

    def test_json_station_without_any_outline_is_refused(self):
        with self.assertRaises(ValueError):
            yb.parse_json({'blade': [{'pos': 0.1, 'chord': 0.05, 'twist': 0},
                                     {'pos': 0.2, 'chord': 0.04, 'twist': 0}]})

    def test_example_json_reads(self):
        blade = yb.load_blade(JSON_EXAMPLE)
        self.assertEqual(len(blade.stations), 18)
        self.assertEqual(blade.name, 'NACA 4812 TSR5')


class SectionGeometry(unittest.TestCase):
    def test_doubled_points_removed_and_orientation_fixed(self):
        sel = naca4(0.04, 0.4, 0.12)
        doubled = sel[:20] + [sel[19]] + sel[20:]
        self.assertEqual(yb.clean_outline(doubled), sel)
        self.assertEqual(yb.clean_outline(list(reversed(sel))), sel)

    def test_trailing_edge_opened_to_request(self):
        st = yb.Station(10.0, 5.0, 12.0, 0.3)
        pts, opened = yb.station_outline(st, naca4(0.04, 0.4, 0.12), 0.08)   # 0.8 mm
        self.assertTrue(opened)
        self.assertAlmostEqual(math.dist(pts[0], pts[-1]), 0.08, places=6)

    def test_thick_trailing_edge_left_alone(self):
        blunt = [(x, y + (0.01 if i < 40 else -0.01) * x) for i, (x, y) in enumerate(naca4(0.04, 0.4, 0.12))]
        st = yb.Station(10.0, 5.0, 0.0, 0.25)
        pts, opened = yb.station_outline(st, blunt, 0.05)
        self.assertFalse(opened)

    def test_nose_untouched_by_trailing_edge(self):
        sel = naca4(0.04, 0.4, 0.12)
        thick = yb.thicken_trailing_edge(sel, 0.02)
        i = yb._nose(sel)
        for a, b in zip(sel[i - 5:i + 6], thick[i - 5:i + 6]):
            self.assertLess(abs(a[1] - b[1]), 1e-5)      # 0.001 % of the chord

    def test_same_placement_as_v2(self):
        """Away from the trailing edge, v3 puts every point where v2 did, up to
        one common shift from centring on interpolated rather than nearest
        points."""
        profile = yb.read_afl(AFL_4812)
        stations, _ = yb.read_bld(BLD_4812)
        for st in stations[::5]:
            new, _ = yb.station_outline(st, profile, 0.0)
            old = v2_outline(yb.clean_outline(profile), st.chord, st.twist, st.p_axis, stations[0].p_axis)
            self.assertEqual(len(new), len(old))
            shifts = [(a[0] - b[0], a[1] - b[1]) for a, b, (x, _y) in
                      zip(new, old, yb.clean_outline(profile)) if x < 0.9]
            sx = sum(s[0] for s in shifts) / len(shifts)
            sy = sum(s[1] for s in shifts) / len(shifts)
            self.assertLess(math.hypot(sx, sy), 0.02)           # < 0.2 mm
            # the 0.02 mm minimum trailing-edge opening moves the aft points a little
            for dx, dy in shifts:
                self.assertLess(math.hypot(dx - sx, dy - sy), 0.003)   # cm

    def test_thinning_drops_stations_a_straight_blend_reproduces(self):
        prof = naca4(0.04, 0.4, 0.12)
        sts = [yb.Station(5.0 + i, 8.0 - 0.2 * i, 10.0, 0.25) for i in range(21)]  # linear taper
        outs = [yb.station_outline(s, prof, 0.05)[0] for s in sts]
        zs = [s.pos for s in sts]
        self.assertEqual(yb.thin_stations(zs, outs, 0.005), [0, 20])

    def test_thinning_keeps_a_kink(self):
        prof = naca4(0.04, 0.4, 0.12)
        sts = [yb.Station(5.0 + i, 8.0 - (0.2 * i if i <= 10 else 2.0 + 0.05 * (i - 10)), 10.0, 0.25)
               for i in range(21)]
        outs = [yb.station_outline(s, prof, 0.05)[0] for s in sts]
        self.assertEqual(yb.thin_stations([s.pos for s in sts], outs, 0.005), [0, 10, 20])

    def test_thinning_error_is_bounded(self):
        """Every left-out station lies within the tolerance of the straight
        blend of the kept stations around it."""
        blade = yb.load_blade(BLD_4812, AFL_4812)
        tol = 0.005
        full = yb.plan_blade(blade, 0.05, 0.0, True)
        thin = yb.plan_blade(blade, 0.05, tol, True)
        self.assertLess(thin.used, full.used)
        for z, out in zip(full.zs, full.outlines):
            k = max(i for i, zz in enumerate(thin.zs) if zz <= z + 1e-12)
            if k == len(thin.zs) - 1:
                continue
            t = (z - thin.zs[k]) / (thin.zs[k + 1] - thin.zs[k])
            for a, b, p in zip(thin.outlines[k], thin.outlines[k + 1], out):
                ex = p[0] - (a[0] + t * (b[0] - a[0]))
                ey = p[1] - (a[1] + t * (b[1] - a[1]))
                self.assertLessEqual(math.hypot(ex, ey), tol + 1e-9)

    def test_start_at_zero(self):
        blade = yb.load_blade(BLD_4812, AFL_4812_LR)
        self.assertAlmostEqual(yb.plan_blade(blade, 0.05, 0.005, True).zs[0], 0.0)
        self.assertAlmostEqual(yb.plan_blade(blade, 0.05, 0.005, False).zs[0], 9.158)


class FakeInput:
    def __init__(self, iid, name='', value=None, items=None):
        self.id, self.name, self.value = iid, name, value
        self.isEnabled, self.isVisible, self.isFullWidth = True, True, False
        self.tooltip = self.tooltipDescription = ''
        self.formattedText = ''
        self.listItems = items

    @property
    def selectedItem(self):
        return next(i for i in self.listItems if i.isSelected)


class FakeList(list):
    def add(self, name, selected):
        item = type('Item', (), {})()
        item.name, item.isSelected = name, selected
        self.append(item)
        return item


class FakeInputs:
    def __init__(self, registry=None):
        self.items = {} if registry is None else registry

    def _add(self, iid, name='', value=None, items=None):
        assert iid not in self.items, f'duplicate input id {iid}'
        self.items[iid] = FakeInput(iid, name, value, items)
        return self.items[iid]

    def itemById(self, iid):
        return self.items.get(iid)

    def addGroupCommandInput(self, iid, name):
        group = self._add(iid, name)
        group.children = FakeInputs(self.items)     # ids are unique across the dialog
        group.isExpanded = False
        return group

    def addBoolValueInput(self, iid, name, is_check, res, value):
        return self._add(iid, name, value)

    def addDropDownCommandInput(self, iid, name, style):
        return self._add(iid, name, None, FakeList())

    def addIntegerSpinnerCommandInput(self, iid, name, low, high, step, value):
        assert low <= value <= high
        return self._add(iid, name, value)

    def addValueInput(self, iid, name, unit, vi):
        number, u = vi.stringValue.split()
        return self._add(iid, name, float(number) * {'mm': 0.1, 'cm': 1.0}[u])

    def addTextBoxCommandInput(self, iid, name, text, rows, read_only):
        item = self._add(iid, name)
        item.formattedText, item.numRows = text, rows
        return item


class FakeCommand:
    def __init__(self):
        self.commandInputs = FakeInputs()
        self.execute, self.inputChanged = adsk.core.FakeEvent(), adsk.core.FakeEvent()
        self.validateInputs, self.destroy = adsk.core.FakeEvent(), adsk.core.FakeEvent()
        self.okButtonText = 'OK'
        self.size = self.min_size = None

    def setDialogInitialSize(self, w, h):
        self.size = (w, h)

    def setDialogMinimumSize(self, w, h):
        self.min_size = (w, h)


def args(**kw):
    a = type('Args', (), {})()
    for k, v in kw.items():
        setattr(a, k, v)
    return a


class FusionBuild(unittest.TestCase):
    def setUp(self):
        adsk.core.Application._app = None
        adsk.terminated = False
        self.app = adsk.core.Application.get()
        self.design = adsk.fusion.Design()
        self.app.activeProduct = self.design

    def build(self, blade, te=0.05, tol=0.005, **kw):
        plan = yb.plan_blade(blade, te, tol, True)
        body, summary = yb.build_blade(self.design, self.design.rootComponent, plan, blade.name, **kw)
        return plan, body, summary

    def test_qblade_example_builds(self):
        blade = yb.load_blade(BLD_4812, AFL_4812)
        plan, body, _ = self.build(blade)
        comp = self.design.rootComponent
        self.assertEqual(len(comp.sketches), plan.used)
        self.assertEqual(len(comp.constructionPlanes), plan.used - 1)    # station 1 on the XY plane
        loft = comp.features.loftFeatures.made[0]
        self.assertEqual(len(loft.input.loftSections), plan.used)
        self.assertTrue(loft.input.isSolid)
        self.assertEqual(body.name, '4812_TSR5_-_3')
        self.assertTrue(all(not s.isLightBulbOn for s in comp.sketches))
        self.assertTrue(all(not p.isLightBulbOn for p in comp.constructionPlanes))
        self.assertEqual(len(self.design.timeline.timelineGroups), 1)
        # sections are where the plan says, and the blade is as long as the file says
        zs = [sec[0][2] for sec in body.sections]
        self.assertAlmostEqual(zs[0], 0.0)
        self.assertAlmostEqual(zs[-1], 36.0 - 9.158)

    def test_sharp_trailing_edge_closes(self):
        # the LR file has a perfectly sharp trailing edge; v2 closed it with a zero-length line
        blade = yb.load_blade(BLD_4812, AFL_4812_LR)
        self.build(blade, te=0.0)
        for s in self.design.rootComponent.sketches:
            self.assertEqual(s.profiles.count, 1)

    def test_other_sketches_stay_visible(self):
        mine = self.design.rootComponent.sketches.add(self.design.rootComponent.xYConstructionPlane)
        self.build(yb.load_blade(BLD_0012, AFL_0012))
        self.assertTrue(mine.isLightBulbOn)

    def test_guide_rails_and_centre_of_mass(self):
        plan, body, summary = self.build(yb.load_blade(BLD_4812, AFL_4812_LR),
                                         guide_rails=True, center_mass=True)
        comp = self.design.rootComponent
        guide = comp.sketches[-1]
        self.assertEqual(len(guide.splines), 2)
        self.assertTrue(guide.splines[1].isConstruction)
        self.assertEqual(len(comp.features.moveFeatures.made), 1)
        self.assertTrue(summary)

    def test_direct_design_has_no_timeline_group(self):
        self.design = adsk.fusion.Design(adsk.fusion.DesignTypes.DirectDesignType)
        self.app.activeProduct = self.design
        self.build(yb.load_blade(BLD_4812, AFL_4812_LR))
        self.assertEqual(len(self.design.timeline.timelineGroups), 0)

    def test_json_with_own_outlines_builds(self):
        rows = [{'pos': 0.05 + 0.4 * i / 24, 'chord': 0.09 - 0.045 * i / 24, 'twist': 38 - 35 * i / 24,
                 'p_axis': 0.25, 'points': naca4(0.04, 0.4, 0.18 - 0.08 * min(i / 17, 1))}
                for i in range(25)]
        blade = yb.parse_json({'meta': {'name': 'tapered'}, 'blade': rows})
        plan, body, _ = self.build(blade)
        self.assertGreater(plan.used, 2)
        # thickness really changes along the blade: root section thicker than tip section
        def thickness(sec):
            ys = [math.hypot(p[0], p[1]) for p in sec]
            return max(ys)
        root = body.sections[0]
        tip = body.sections[-1]
        t_root = max(p[1] for p in yb.clean_outline(rows[0]['points'])) - min(p[1] for p in yb.clean_outline(rows[0]['points']))
        t_tip = max(p[1] for p in yb.clean_outline(rows[-1]['points'])) - min(p[1] for p in yb.clean_outline(rows[-1]['points']))
        self.assertGreater(t_root, t_tip + 0.07)
        self.assertEqual(len(root), len(tip))


OPTIONS = {'split': False, 'foot': False, 'rotor': False, 'cut_at': 0.0, 'pin': 0.3, 'pin_depth': 1.5,
           'shaft': 0.84, 'screws': False, 'screw': 0.4}


def club_blade(hub=0.06):
    """About the club's 40 cm blade: 87 mm chord and 38 degrees at the root."""
    rows = [{'pos': hub + 0.4 * i / 24, 'chord': 0.087 - 0.042 * i / 24, 'twist': 38 * (1 - i / 24) ** 2 + 3,
             'points': naca4(0.04, 0.4, 0.18 - 0.08 * min(i / 12, 1))} for i in range(25)]
    return yb.parse_json({'meta': {'name': 'club', 'num_blades': 3}, 'blade': rows})


class PrintedParts(unittest.TestCase):
    """Foot, hub, split and rotor, probed point by point in the bodies that
    the fake Fusion builds."""

    def build(self, blades=3, hub=0.06, **options):
        self.design = adsk.fusion.Design()
        comp = self.design.rootComponent
        self.bystander = adsk.fusion.Body([], lambda x, y, z: True)      # something the user made
        comp.bodies.append(self.bystander)
        plan = yb.plan_blade(club_blade(hub), 0.05, 0.005, False)
        parts = yb.plan_parts(plan, dict(OPTIONS, **options), blades)
        yb.build_blade(self.design, comp, plan, 'club', parts=parts)
        self.assertIs(comp.bodies[0], self.bystander)
        self.assertTrue(self.bystander.has(0, 0, 3))                     # never cut
        self.assertTrue(all(not s.isLightBulbOn for s in comp.sketches))
        self.assertTrue(all(not p.isLightBulbOn for p in comp.constructionPlanes))
        self.assertEqual(len(self.design.timeline.timelineGroups), 1)
        return plan, parts, comp.bodies[1:]

    def named(self, bodies, end):
        return next(b for b in bodies if b.name.endswith(end) or b.name.startswith(end))

    def test_nothing_asked_for_is_one_body(self):
        _, _, bodies = self.build()
        self.assertEqual([b.name for b in bodies], ['club'])

    def test_split_with_pins(self):
        plan, p, bodies = self.build(split=True)
        self.assertEqual(sorted(b.name for b in bodies), ['club root part', 'club tip part'])
        root, tip = self.named(bodies, 'root part'), self.named(bodies, 'tip part')
        self.assertAlmostEqual(p.cut, 26.0)
        self.assertEqual(len(p.pins), 2)
        self.assertGreater(math.dist(*p.pins), 2.0)
        for x, y in p.pins:
            self.assertFalse(root.has(x, y, 26 - 1.45) or tip.has(x, y, 26 + 1.45))
            self.assertTrue(root.has(x, y, 26 - 1.55) and tip.has(x, y, 26 + 1.55))
            # a wall all the way round, along the whole hole
            reach = p.pin_diameter / 2 + 0.9 * yb.PIN_WALL
            for k in range(24):
                a = 2 * math.pi * k / 24
                for z, part in ((26 - 1.49, root), (26 - 0.01, root), (26 + 0.01, tip), (26 + 1.49, tip)):
                    self.assertTrue(part.has(x + reach * math.cos(a), y + reach * math.sin(a), z))

    def test_cut_where_asked(self):
        _, p, _ = self.build(split=True, cut_at=12.0)
        self.assertAlmostEqual(p.cut, 18.0)
        with self.assertRaisesRegex(ValueError, 'too close'):
            self.build(split=True, cut_at=39.0)

    def test_pin_limit_in_the_message_is_true(self):
        with self.assertRaisesRegex(ValueError, 'at most') as caught:
            self.build(split=True, pin=1.2)
        most = float(str(caught.exception).split('at most ')[1].split(' ')[0]) / 10
        self.build(split=True, pin=most - 0.01)

    def test_foot_fits_the_hub(self):
        for blades in (2, 3, 4, 5):
            _, _, bodies = self.build(blades, foot=True)
            blade, back, front = [self.named(bodies, n) for n in ('club', 'Hub back', 'Hub front')]
            dome = self.named(bodies, 'Hub dome')
            self.assertEqual(len(bodies), 4)
            steps = lambda a, b, n: [a + (b - a) * (k + 0.5) / n for k in range(n)]
            for x in steps(-5.2, 5.2, 70):
                for y in steps(-2.5, 2.0, 46):
                    for z in steps(-5.2, 7, 80):
                        self.assertLessEqual(sum(b.has(x, y, z) for b in (blade, back, front, dome)), 1, (x, y, z))

    def test_hub_holds_the_blade(self):
        _, _, bodies = self.build(5, foot=True)
        blade, back, front = [self.named(bodies, n) for n in ('club', 'Hub back', 'Hub front')]
        # one piece from the plate to the blade
        for z in (3.5, 3.89, 3.91, 5.08, 5.1, 5.5, 5.99, 6.01, 7.0):
            self.assertTrue(blade.has(0, 0, z), z)
        for k in range(5):
            turn = lambda x, y, z: yb._round_y(x, y, z, 2 * math.pi * k / 5)
            for side in (-1, 1):
                self.assertTrue(blade.has(side * 1.95, 0.5, 3.85))
                # plastic outside the plate in both halves: it cannot be pulled out ...
                self.assertTrue(back.has(*turn(side * 1.95, 0.5, 3.95)))
                self.assertTrue(front.has(*turn(side * 1.95, -0.5, 3.95)))
                # ... and beside it: it cannot turn
                self.assertTrue(back.has(*turn(side * 2.1, 0.5, 3.6)))

    def test_every_blade_size_gets_the_same_foot(self):
        feet = []
        for length in (0.2, 0.4, 0.6):
            rows = [{'pos': 0.06 + length * i / 9, 'chord': length * (0.22 - 0.1 * i / 9), 'twist': 30 - 3 * i,
                     'points': naca4(0.04, 0.4, 0.16)} for i in range(10)]
            design = adsk.fusion.Design()
            plan = yb.plan_blade(yb.parse_json({'blade': rows}), 0.05, 0.005, False)
            yb.build_blade(design, design.rootComponent, plan, 'b',
                           parts=yb.plan_parts(plan, dict(OPTIONS, foot=True), 3))
            blade = design.rootComponent.bodies[0]
            feet.append([blade.has(x / 10, y / 10, z / 10) for x in range(-24, 25, 3)
                         for y in range(-18, 19, 3) for z in range(33, 51)])
        self.assertTrue(any(feet[0]))
        self.assertEqual(feet[0], feet[1])
        self.assertEqual(feet[0], feet[2])

    def test_tightening_squeezes_only_the_feet(self):
        """Move the front half back, the feet half as far, until the feet are caught:
        there must still be air between the halves, with room for a poor print."""
        for blades in (2, 5):
            _, _, bodies = self.build(blades, foot=True)
            blade, back, front, dome = [self.named(bodies, n) for n in ('club', 'Hub back', 'Hub front', 'Hub dome')]
            steps = lambda a, b, n: [a + (b - a) * (k + 0.5) / n for k in range(n)]
            play = yb.POCKET[1] - yb.PLATE[1]
            grid = [(x, y, z) for x in steps(-5, 5, 41) for z in steps(-5, 5.1, 43)
                    for y in steps(-2.5, 1.9, 89)]
            for shift in (play - 0.002, play + 0.06):
                caught = 0
                for x, y, z in grid:
                    foot = blade.has(x, y - shift / 2, z)
                    b, f, d = back.has(x, y, z), front.has(x, y - shift, z), dome.has(x, y - shift, z)
                    self.assertFalse(b and f, (x, y, z))        # plastic never meets plastic
                    self.assertFalse(d and f)
                    if shift < play:
                        self.assertFalse(foot and (b or f), (x, y, z))
                    caught += foot and (b or f)
                self.assertEqual(caught > 0, shift > play)
            self.assertGreater(2 * yb.HUB_GAP - play, 0.08)

    def test_the_walls_outside_the_feet_are_whole(self):
        for blades in (2, 5):
            _, _, bodies = self.build(blades, foot=True)
            back, front = self.named(bodies, 'Hub back'), self.named(bodies, 'Hub front')
            for k in range(blades):
                for x in (-1.9, -1.0, 0.0, 1.0, 1.9):
                    for z in range(342, 450, 2):
                        for y in (1.57, 1.7, 1.89):
                            at = lambda y: yb._round_y(x, y, z / 100, 2 * math.pi * k / blades)
                            self.assertTrue(back.has(*at(y)) and front.has(*at(-y)), (x, y, z))

    def test_dome_and_pillar(self):
        _, _, bodies = self.build(3, foot=True)
        back, dome = self.named(bodies, 'Hub back'), self.named(bodies, 'Hub dome')
        front = -yb.HUB_HALF
        # threads catch each other: the dome cannot be pulled straight off
        ring = [(1.93 * math.cos(a / 9), front - 0.01 * k, 1.93 * math.sin(a / 9)) for a in range(56) for k in range(49)]
        self.assertTrue(any(back.has(*p) for p in ring))
        self.assertTrue(any(back.has(x, y + 0.15, z) and dome.has(x, y, z) for x, y, z in ring))
        # room for it to move down when the hub closes
        self.assertFalse(any(dome.has(1.0, front - k / 100, 0) for k in range(98)))
        self.assertTrue(dome.has(0, front - 1.05, 0) and dome.has(0, front - 2.45, 0))
        self.assertTrue(dome.has(3.5, front - 0.02, 0))         # presses above the feet
        for k in range(yb.GRIPS):
            a = 2 * math.pi * k / yb.GRIPS
            self.assertFalse(dome.has(*yb._round_y(0, front - 0.1, 4.75, a)))
            self.assertTrue(dome.has(*yb._round_y(0, front - 0.1, 4.6, a)))
            self.assertTrue(dome.has(*yb._round_y(0, front - 0.1, 4.95, a + math.pi / yb.GRIPS)))

    def test_screws_and_shaft(self):
        for blades in (2, 3, 4, 5):
            _, p, bodies = self.build(blades, foot=True, screws=True)
            self.assertEqual(len(bodies), 3)                    # no dome
            back, front = self.named(bodies, 'Hub back'), self.named(bodies, 'Hub front')
            r0 = p.foot.screw_hole / 2
            for k in range(blades):
                a = math.pi * (2 * k + 1) / blades
                for half, y in ((back, 1.9), (back, 0.1), (front, -0.1), (front, -1.85)):
                    self.assertFalse(half.has(*yb._round_y(0, y, 4.3, a)))
                    for j in range(12):
                        t = 2 * math.pi * j / 12
                        at = ((r0 + 0.15) * math.cos(t), y, 4.3 + (r0 + 0.15) * math.sin(t))
                        self.assertTrue(half.has(*yb._round_y(*at, a)))
            for y in (1.85, 0.0, -1.85):
                self.assertFalse(back.has(0, y, 0))
                self.assertFalse(back.has(1.2, y, 0) or back.has(0, y, -1.2))
            self.assertFalse(back.has(0.7, 1.7, 0))
            self.assertTrue(back.has(0.7, 1.5, 0) and back.has(0.7, -1.85, 0))
            self.assertFalse(front.has(1.95, -1, 0))

    def test_what_the_hub_cannot_take_is_refused(self):
        for options in ({'blades': 6}, {'screws': True, 'screw': 0.9}, {'shaft': 2.0}, {'hub': 0.05}):
            with self.assertRaises(ValueError):
                self.build(foot=True, **options)

    def test_blade_further_out_gets_a_longer_neck(self):
        _, _, bodies = self.build(foot=True, hub=0.08)
        blade = self.named(bodies, 'club')
        self.assertTrue(all(blade.has(0, 0, z / 10) for z in range(35, 90)))

    def test_plate_instead_when_the_shoulder_cannot_be_lofted(self):
        real = yb.Shop.outline
        def outline(shop, *args):
            adsk.fusion.LoftFeatures.refuse_next = True
            return real(shop, *args)
        with mock.patch.object(yb.Shop, 'outline', outline):
            _, _, bodies = self.build(foot=True)
        blade = self.named(bodies, 'club')
        self.assertTrue(all(blade.has(0, 0, z / 10) for z in range(35, 80)))
        self.assertTrue(blade.has(-1.9, 0, 5.5))

    def test_whole_rotor(self):
        plan, p, bodies = self.build(split=True, foot=True, rotor=True)
        self.assertEqual(len(bodies), 9)
        for k in range(3):
            for z in (3.7, 12.0, 40.0):
                px, py = (0.0, 0.0) if z < 4 else [v for v in p.pins[0]] if z < 13 else \
                    yb.edge_points(yb.outline_at(plan, z))[0]
                here = (px + 0.1, py, z)
                self.assertEqual(sum(b.has(*yb._round_y(*here, 2 * math.pi * k / 3)) for b in bodies),
                                 sum(b.has(*here) for b in bodies))
            self.assertEqual(sum(b.has(*yb._round_y(0, 0, 3.7, 2 * math.pi * k / 3)) for b in bodies), 1)


class CommandFlow(unittest.TestCase):
    """The dialog, end to end: run, choose files, Import, close."""

    def setUp(self):
        adsk.core.Application._app = None
        adsk.terminated = False
        self.app = adsk.core.Application.get()
        self.ui = self.app.userInterface
        self.design = adsk.fusion.Design()
        self.app.activeProduct = self.design

    def open_dialog(self):
        yb.run(None)
        cmd_def = self.ui.commandDefinitions.itemById(yb.CMD_ID)
        self.assertEqual(self.ui.commandDefinitions.executed, [yb.CMD_ID])
        cmd = FakeCommand()
        for h in cmd_def.commandCreated:
            h.notify(args(command=cmd))
        self.assertEqual(self.ui.messages, [])
        return cmd

    def click(self, cmd, iid):
        inp = cmd.commandInputs.itemById(iid)
        inp.value = True
        for h in cmd.inputChanged:
            # Fusion hands over the collection the input sits in -- a group's children
            h.notify(args(input=inp, inputs=FakeInputs()))
        self.assertFalse(inp.value)

    def valid(self, cmd):
        a = args(inputs=cmd.commandInputs, areInputsValid=None)
        for h in cmd.validateInputs:
            h.notify(a)
        return a.areInputsValid

    def text(self, cmd, iid):
        return cmd.commandInputs.itemById(iid).formattedText

    def test_layout(self):
        cmd = self.open_dialog()
        self.assertEqual(cmd.okButtonText, 'Import')
        self.assertEqual(cmd.size, yb.DIALOG_SIZE)
        items = cmd.commandInputs.items
        for iid in ('files', 'settings', 'build', 'preview'):
            self.assertTrue(items[iid].isExpanded)
        # labels short enough for Fusion's label column; the rest is in tooltips
        for item in items.values():
            if item.name and not item.isFullWidth and item.id not in ('files', 'settings', 'build', 'measures', 'preview'):
                self.assertLessEqual(len(item.name), 18, item.name)
                self.assertTrue(item.tooltip, item.id)
        for iid in ('bladeFile', 'airfoilFile', 'status', 'bladeBrowse', 'airfoilBrowse'):
            self.assertTrue(items[iid].isFullWidth, iid)
        self.assertIn('Choose a blade file', self.text(cmd, 'status'))

    def test_qblade_pair(self):
        cmd = self.open_dialog()
        self.assertFalse(self.valid(cmd))
        self.ui.next_files = [BLD_4812, AFL_4812]
        self.click(cmd, 'bladeBrowse')
        self.assertIn('<b>4812_TSR5_-_3.bld</b>', self.text(cmd, 'bladeFile'))
        self.assertIn('in folder 4812_TSR5', self.text(cmd, 'bladeFile'))
        self.assertIn('airfoil', self.text(cmd, 'status'))
        self.assertFalse(self.valid(cmd))
        self.click(cmd, 'airfoilBrowse')
        self.assertIn('NACA 4812.afl', self.text(cmd, 'airfoilFile'))
        status = self.text(cmd, 'status')
        self.assertTrue(status.startswith('<b>Ready to import'), status)
        self.assertIn('&bull;', status)
        self.assertTrue(self.valid(cmd))

        for h in cmd.execute:
            h.notify(args(command=cmd))
        title, text = self.ui.messages[-1]
        self.assertIn('created', text, text)
        self.assertEqual(len(self.design.rootComponent.bodies), 1)

        for h in cmd.destroy:
            h.notify(args(command=cmd))
        self.assertTrue(adsk.terminated)
        yb.stop(None)
        self.assertIsNone(self.ui.commandDefinitions.itemById(yb.CMD_ID))

    def test_json_needs_no_airfoil(self):
        cmd = self.open_dialog()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        self.assertFalse(cmd.commandInputs.itemById('airfoilBrowse').isVisible)
        self.assertFalse(cmd.commandInputs.itemById('airfoilFile').isVisible)
        self.assertTrue(self.valid(cmd))
        for h in cmd.execute:
            h.notify(args(command=cmd))
        self.assertIn('created', self.ui.messages[-1][1])

    def test_file_names_are_escaped(self):
        self.assertNotIn('<script>', yb._file_html('/tmp/<script>.json', ''))

    def test_bad_file_reports_instead_of_crashing(self):
        cmd = self.open_dialog()
        with tempfile.NamedTemporaryFile('w', suffix='.json', delete=False) as f:
            f.write('{"blade": []}')
        try:
            self.ui.next_files = [f.name]
            self.click(cmd, 'bladeBrowse')
            self.assertIn('Problem', self.text(cmd, 'status'))
            for h in cmd.execute:
                h.notify(args(command=cmd))
            self.assertIn('Import failed', self.ui.messages[-1][1])
        finally:
            os.remove(f.name)

    def test_changing_a_setting_updates_the_preview(self):
        cmd = self.open_dialog()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        before = self.text(cmd, 'status')
        tol = cmd.commandInputs.itemById('tolerance')
        tol.value = 0.0
        for h in cmd.inputChanged:
            h.notify(args(input=tol, inputs=FakeInputs()))
        self.assertNotEqual(before, self.text(cmd, 'status'))
        self.assertIn('18 of 18 stations', self.text(cmd, 'status'))

    def tick(self, cmd, **values):
        for iid, value in values.items():
            inp = cmd.commandInputs.itemById(iid)
            inp.value = value
            for h in cmd.inputChanged:
                h.notify(args(input=inp, inputs=FakeInputs()))

    def test_whole_rotor_from_the_dialog(self):
        cmd = self.open_dialog()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        self.tick(cmd, split=True, foot=True, rotor=True, pin=0.2)
        status = self.text(cmd, 'status')
        self.assertTrue(status.startswith('<b>Ready'), status)
        self.assertNotIn('further out', status)         # this blade begins at 92 mm
        for h in cmd.execute:
            h.notify(args(command=cmd))
        self.assertIn('created', self.ui.messages[-1][1], self.ui.messages[-1][1])
        self.assertEqual(len(self.design.rootComponent.bodies), 9)       # 2 hub halves, a dome and 3 x 2

    def test_a_blade_designed_for_a_smaller_hub_is_moved_out(self):
        with open(JSON_EXAMPLE) as f:
            data = json.load(f)
        first = data['blade'][0]['pos']
        for row in data['blade']:
            row['pos'] = row['pos'] - first + 0.05
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'fifty.json')
            with open(path, 'w') as f:
                json.dump(data, f)
            cmd = self.open_dialog()
            self.ui.next_files = [path]
            self.click(cmd, 'bladeBrowse')
            self.tick(cmd, foot=True)
            self.assertIn('10 mm further out', self.text(cmd, 'status'))
            for h in cmd.execute:
                h.notify(args(command=cmd))
            self.assertIn('created', self.ui.messages[-1][1], self.ui.messages[-1][1])

    def test_a_measure_that_does_not_fit_builds_nothing(self):
        cmd = self.open_dialog()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        self.tick(cmd, split=True, pin=1.5)
        self.assertIn('too thick', self.text(cmd, 'status'))
        for h in cmd.execute:
            h.notify(args(command=cmd))
        self.assertIn('Import failed', self.ui.messages[-1][1])
        self.assertEqual(self.design.rootComponent.bodies, [])

    def test_blade_count_comes_from_the_file(self):
        with open(JSON_EXAMPLE) as f:
            data = json.load(f)
        data['meta'] = dict(data.get('meta') or {}, num_blades=5)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'five.json')
            with open(path, 'w') as f:
                json.dump(data, f)
            cmd = self.open_dialog()
            self.ui.next_files = [path]
            self.click(cmd, 'bladeBrowse')
            self.assertEqual(cmd.commandInputs.itemById('blades').value, 5)

    def test_cancelled_file_dialog_keeps_the_old_file(self):
        cmd = self.open_dialog()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        self.ui.next_files = []          # the user presses Cancel
        self.click(cmd, 'bladeBrowse')
        self.assertIn('NACA4812_TSR5.json', self.text(cmd, 'bladeFile'))

    def test_no_design_open(self):
        cmd = self.open_dialog()
        self.app.activeProduct = object()
        self.ui.next_files = [JSON_EXAMPLE]
        self.click(cmd, 'bladeBrowse')
        for h in cmd.execute:
            h.notify(args(command=cmd))
        self.assertIn('Open a design', self.ui.messages[-1][1])

    def test_running_twice_does_not_duplicate_the_command(self):
        yb.run(None)
        yb.run(None)          # a previous run that never ended
        self.assertEqual(len(self.ui.commandDefinitions.items), 1)


if __name__ == '__main__':
    unittest.main()
