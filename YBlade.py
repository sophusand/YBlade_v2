#Author-Jan Mrázek, updated by sophusand / Fysik Klubben
#Description-Import a wind turbine blade (QBlade .bld + .afl, or one combined .json) into Fusion 360 ready to print.

"""
YBlade v4 -- import a wind turbine blade into Fusion 360, ready to print.

Input is either
  * a QBlade blade file (.bld, QBlade CE 2.x or v0.963) plus the airfoil it
    uses (.afl), or
  * one combined .json file that holds the stations and the section outline,
    optionally a different outline per station (see README.md).

Every station becomes its own sketch on its own construction plane, and the
blade is one loft through all of them. On request the blade also gets a foot
and a matching hub, is split in two with holes for dowel pins,
and is copied round the hub to a whole rotor. The file-reading and geometry code
above the "Fusion" line does not touch the Fusion API, so it can be tested
outside Fusion (see tests/).
"""

import html
import json
import math
import os
import traceback

import adsk.core
import adsk.fusion

VERSION = '4.0.0'
CMD_ID = 'YBladeV4Import'
CMD_NAME = 'YBlade v4: import blade'

# Fusion works in centimetres internally.
UNIT_TO_CM = {'meter': 100.0, 'decimeter': 10.0, 'centimeter': 1.0, 'millimeter': 0.1}
UNIT_ALIASES = {'m': 'meter', 'meters': 'meter', 'metre': 'meter', 'dm': 'decimeter',
                'cm': 'centimeter', 'mm': 'millimeter', 'millimeters': 'millimeter'}

# A closing line shorter than this between the two trailing-edge ends cannot
# form a closed sketch profile, whatever the user asks for.
MIN_TE_GAP_CM = 0.002

# Fixed measures of the printed parts, cm.
PIN_PLAY = 0.02             # pin hole diameter minus pin diameter
PIN_WALL = 0.10             # least plastic between a pin hole and the blade's surface

# The club's standard blade foot and the hub it fits, cm. A plate on a round neck
# is caught between the two halves of the hub. The measures are taken from the
# club's own "Wing Grabber" parts, except that the plate is 4.6 mm thick, not
# 4.1: it is the weakest link, and their pocket has the room. Every blade gets the same foot, whatever its
# size, so any blade fits any hub. Do not change them, or old and new parts stop
# fitting each other.
ROOT = 6.0                  # where the blade begins, from the rotor centre
PLATE = (4.02, 3.028)       # in the plane of the rotor, and along the shaft
PLATE_CORNER = 0.14         # cut off the corners: the pocket is rounded there
PLATE_TOP, PLATE_BOTTOM = 3.897, 3.437
NECK_RADIUS, NECK_TOP = 1.52, 5.087
COLLAR = 0.18               # 45 degree reinforcement between plate and neck
POCKET = (4.08, 3.089)
POCKET_BOTTOM = 3.417
BORE_RADIUS, MOUTH = 1.55, 0.24
HUB_RADIUS = 5.0
HUB_HALF = 1.905            # half the hub's thickness
# Half the gap between the hub's halves. The feet have 0.6 mm of play in their
# pockets, so tightening moves the halves 0.6 mm together. The gap is 1.5 mm: the
# feet are squeezed long before plastic meets plastic, and take the whole force.
HUB_GAP = 0.075
PILLAR_RADIUS, PILLAR_HOLE = 1.99, 2.02
# The dome screws onto the pillar and presses the halves together. All measured from
# the hub's front face, as on the club's own dome, so old and new fit each other.
THREAD = ('ISO Metric profile', 'M40x3', '6g')
THREAD_RADIUS = 2.0
THREAD_BELOW, THREAD_ABOVE = 0.2, 0.5
THREAD_PLAY = 1.024         # the dome's thread is this much wider: 0.45 mm on the radius
DOME_ROOM = 1.0             # depth of the threaded hole in the dome
DOME = [(0.0, 2.5), (0.3, 2.492), (1.0, 2.413), (2.0, 2.158), (3.0, 1.747), (4.0, 1.191), (4.4, 0.93),
        (4.6, 0.791), (4.7, 0.705), (4.8, 0.591), (4.9, 0.427), (4.98, 0.19), (5.0, 0.0)]
GRIPS, GRIP_CIRCLE, GRIP_RADIUS = 15, 5.39, 0.742
SCREW_CIRCLE = 4.3          # with screws instead: that clamp the halves, one between each pair of blades
MOUNT_CIRCLE, MOUNT_HOLE = 1.2, 0.59    # four bolts to the generator's flange
RECESS_RADIUS, RECESS = 1.62, 0.3       # room for that flange in the back
HUB_BLADES = (2, 5)         # more pockets than five run into each other
SCREW_PLAY = 0.04           # screw hole diameter minus screw diameter

handlers = []
_last_folder = ''


class Station:
    """One blade section. Lengths in cm, angles in degrees."""

    def __init__(self, pos, chord, twist, p_axis=0.25, offset_x=0.0, offset_y=0.0,
                 points=None, foil=''):
        self.pos = pos
        self.chord = chord
        self.twist = twist
        self.p_axis = p_axis
        self.offset_x = offset_x
        self.offset_y = offset_y
        self.points = points        # own outline (unit chord), or None for the shared one
        self.foil = foil


class BladeData:
    """Everything read from the input files, plus notes worth showing the user."""

    def __init__(self, stations, outline, name, notes, blades=None):
        self.stations = stations
        self.outline = outline      # shared outline (unit chord); None if every station has its own
        self.name = name
        self.notes = notes
        self.blades = blades        # number of blades, when the file says


# ===================================================================== reading files

def _unit_factor(unit, default='meter'):
    key = (unit or default).strip().lower()
    key = UNIT_ALIASES.get(key, key)
    if key not in UNIT_TO_CM:
        raise ValueError(f'Unknown unit "{unit}". Use meter, decimeter, centimeter or millimeter.')
    return UNIT_TO_CM[key]


def parse_afl_lines(lines):
    """Airfoil coordinates from an .afl/.dat file: Selig format (one loop from
    the trailing edge over the top to the nose and back along the bottom) or
    Lednicer format (top and bottom as two runs from the nose, after a line
    with the point counts)."""
    rows = []
    for line in lines:
        tokens = line.replace(',', ' ').split()
        if len(tokens) < 2:
            continue
        try:
            rows.append((float(tokens[0]), float(tokens[1])))
        except ValueError:
            continue                # the name line, or a comment
    if not rows:
        raise ValueError('The airfoil file contains no coordinates.')

    if rows[0][0] > 1.5 and rows[0][1] > 1.5:
        # Lednicer: "n_upper n_lower", then the upper and the lower surface,
        # both running from the leading edge to the trailing edge.
        n_up, n_lo = int(round(rows[0][0])), int(round(rows[0][1]))
        upper, lower = rows[1:1 + n_up], rows[1 + n_up:1 + n_up + n_lo]
        if len(upper) != n_up or len(lower) != n_lo:
            raise ValueError('The airfoil file looks like Lednicer format, but the point '
                             'counts in its header do not match the data.')
        rows = list(reversed(upper)) + lower[1:]
    return rows


def read_afl(path):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return parse_afl_lines(f.readlines())
    except OSError as err:
        raise ValueError(f'Could not read the airfoil file: {err}')


def parse_bld_lines(lines, unit='meter'):
    """Stations from a QBlade blade file, and notes about what was left out.

    QBlade CE 2.x: POS CHORD TWIST OFFSET_X OFFSET_Y P_AXIS POLAR_FILE
    QBlade v0.963: POS CHORD TWIST OFFSET P_AXIS (data from line 4)
    """
    k = _unit_factor(unit)
    new_format, start = False, 3
    for i, line in enumerate(lines):
        if 'Blade Data' in line:
            new_format = True
            for j in range(i + 1, len(lines)):
                if 'POS_[m]' in lines[j]:
                    start = j + 1
                    break
            break

    stations, circular, foil_count = [], 0, {}
    any_offset = False
    for line in lines[start:]:
        tokens = line.split()
        if len(tokens) < 5 or line.strip().startswith('-'):
            continue
        try:
            pos, chord, twist = float(tokens[0]) * k, float(tokens[1]) * k, float(tokens[2])
            if new_format:
                if len(tokens) < 6:
                    continue
                ox, oy, p_axis = float(tokens[3]) * k, float(tokens[4]) * k, float(tokens[5])
                foil = ' '.join(tokens[6:])
            else:
                ox, oy, p_axis = float(tokens[3]) * k, 0.0, float(tokens[4])
                foil = ''
        except ValueError:
            continue
        if 'circular' in foil.lower():
            circular += 1           # a cylinder root section, not an airfoil
            continue
        if foil:
            foil_count[foil] = foil_count.get(foil, 0) + 1
        any_offset = any_offset or abs(ox) > 1e-9 or abs(oy) > 1e-9
        stations.append(Station(pos, chord, twist, p_axis, ox, oy, None, foil))

    notes = []
    if circular:
        notes.append(f'Skipped {circular} circular root section(s). The blade starts at the first '
                     f'airfoil section; model the root fitting yourself.')
    if len(foil_count) > 1:
        main = max(foil_count, key=foil_count.get)
        notes.append(f'The blade uses {len(foil_count)} different airfoil polars. Every section gets '
                     f'the shape from the airfoil file you chose (most sections use '
                     f'{os.path.basename(main)}).')
    if any_offset:
        notes.append('The blade file has offsets (sweep or prebend). They are ignored: every '
                     'section is stacked on its pitch axis.')
    return stations, notes


def read_bld(path, unit='meter'):
    try:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return parse_bld_lines(f.readlines(), unit)
    except OSError as err:
        raise ValueError(f'Could not read the blade file: {err}')


def parse_json(data, unit=None):
    """Stations and outline(s) from the combined format (see README.md)."""
    meta = data.get('meta') or {}
    k = _unit_factor(unit or meta.get('units'), 'meter')

    shared = None
    airfoil = data.get('airfoil') or {}
    if airfoil.get('coordinates'):
        shared = parse_afl_lines(f'{x} {y}' for x, y in airfoil['coordinates'])

    rows = data.get('blade') or []
    if len(rows) < 2:
        raise ValueError('The file needs at least two stations under "blade".')

    stations, notes, own = [], [], 0
    any_offset = False
    for n, row in enumerate(rows, start=1):
        try:
            points = None
            if row.get('points'):
                points = parse_afl_lines(f'{x} {y}' for x, y in row['points'])
                own += 1
            elif shared is None:
                raise ValueError('it has no "points" and the file has no shared "airfoil"')
            ox = float(row.get('offset_x', 0.0)) * k
            oy = float(row.get('offset_y', 0.0)) * k
            any_offset = any_offset or abs(ox) > 1e-9 or abs(oy) > 1e-9
            stations.append(Station(float(row['pos']) * k, float(row['chord']) * k,
                                    float(row['twist']), float(row.get('p_axis', 0.25)),
                                    ox, oy, points))
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f'Station {n} in the file is not valid: {err}')

    if own:
        notes.append(f'{own} of {len(stations)} stations have their own section outline.')
    if any_offset:
        notes.append('The file has offsets (sweep or prebend). They are ignored: every section '
                     'is stacked on its pitch axis.')
    try:
        blades = int(meta.get('num_blades') or 0) or None
    except (TypeError, ValueError):
        blades = None
    return BladeData(stations, shared, meta.get('name') or '', notes, blades)


def read_json(path, unit=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except OSError as err:
        raise ValueError(f'Could not read the file: {err}')
    except ValueError as err:
        raise ValueError(f'The file is not valid JSON: {err}')
    blade = parse_json(data, unit)
    if not blade.name:
        blade.name = os.path.splitext(os.path.basename(path))[0]
    return blade


def load_blade(blade_path, airfoil_path=None, unit=None):
    """Read the input files into a BladeData. `unit` None means: from the file
    (.json meta.units, else metres; QBlade files are always in metres)."""
    if blade_path.lower().endswith('.json'):
        return read_json(blade_path, unit)
    if not airfoil_path:
        raise ValueError('A QBlade blade file needs an airfoil file (.afl) as well.')
    outline = read_afl(airfoil_path)
    stations, notes = read_bld(blade_path, unit or 'meter')
    if len(stations) < 2:
        raise ValueError('Found fewer than two airfoil sections in the blade file.')
    name = os.path.splitext(os.path.basename(blade_path))[0]
    return BladeData(stations, outline, name, notes)


# ================================================================= section geometry

def clean_outline(points):
    """Drop repeated points (a doubled nose point makes the sketch spline fail)
    and turn the loop so it runs trailing edge -> top -> nose -> bottom."""
    pts = [points[0]]
    for p in points[1:]:
        if abs(p[0] - pts[-1][0]) > 1e-9 or abs(p[1] - pts[-1][1]) > 1e-9:
            pts.append(p)
    if len(pts) < 5:
        raise ValueError('The section outline has fewer than five distinct points.')
    area = sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]))
    if area < 0:
        pts.reverse()               # bottom surface first -> flip to top first
    return pts


def _nose(pts):
    return min(range(len(pts)), key=lambda i: (pts[i][0], abs(pts[i][1])))


def thicken_trailing_edge(pts, gap):
    """Open the trailing edge to at least `gap` (fraction of chord).

    The extra thickness is added to the aft part of the section only (it grows
    with x**3 from the nose), so the nose and the front of the section keep
    their shape. A real gap is also what lets the trailing edge close with a
    proper line, and what a 3D printer can actually make.
    """
    now = pts[0][1] - pts[-1][1]
    if now >= gap:
        return list(pts)
    add = (gap - now) / 2.0
    i_nose = _nose(pts)
    x0 = pts[i_nose][0]
    span = max(max(p[0] for p in pts) - x0, 1e-9)
    out = []
    for i, (x, y) in enumerate(pts):
        w = max(0.0, (x - x0) / span) ** 3
        if i < i_nose:
            out.append((x, y + add * w))
        elif i > i_nose:
            out.append((x, y - add * w))
        else:
            out.append((x, y))
    return out


def _surface_y(run, x):
    """y on one surface at x. `run` goes from the nose to the trailing edge."""
    for (x0, y0), (x1, y1) in zip(run, run[1:]):
        if min(x0, x1) <= x <= max(x0, x1) and abs(x1 - x0) > 1e-12:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return min(run, key=lambda p: abs(p[0] - x))[1]


def mid_thickness(pts, x):
    """Middle between the top and the bottom surface at chord position x."""
    i = _nose(pts)
    top = list(reversed(pts[:i + 1]))
    bottom = pts[i:]
    return 0.5 * (_surface_y(top, x) + _surface_y(bottom, x))


def station_outline(station, shared, te_gap_cm):
    """The station's outline in its sketch plane, in cm: pitch axis at the
    origin, the section centred on its own thickness there, turned by the
    twist. Returns (points, whether the trailing edge had to be opened)."""
    pts = clean_outline(station.points or shared)
    gap = max(te_gap_cm, MIN_TE_GAP_CM) / station.chord
    opened = pts[0][1] - pts[-1][1] < gap - 1e-12
    pts = thicken_trailing_edge(pts, gap)
    c, p = station.chord, station.p_axis
    dy = -mid_thickness(pts, p) * c
    t = math.radians(station.twist)
    ct, st = math.cos(t), math.sin(t)
    out = []
    for x, y in pts:
        px, py = x * c - p * c, y * c + dy
        out.append((px * ct - py * st, px * st + py * ct))
    return out, opened


def thin_stations(zs, outlines, tolerance_cm):
    """Indices of the stations worth keeping.

    A station is left out when blending its two neighbours puts every point of
    its outline within `tolerance_cm` of where it should be -- the loft between
    the remaining stations then passes it anyway. Stations where the shape
    bends are kept. (Douglas-Peucker on whole outlines.)
    """
    n = len(zs)
    if n <= 2 or tolerance_cm <= 0:
        return list(range(n))
    if len({len(o) for o in outlines}) != 1:
        return list(range(n))      # outlines do not correspond point by point

    def worst(a, b):
        best, where = -1.0, None
        za, zb = zs[a], zs[b]
        for k in range(a + 1, b):
            t = (zs[k] - za) / (zb - za)
            dev = 0.0
            for (xa, ya), (xb, yb), (xk, yk) in zip(outlines[a], outlines[b], outlines[k]):
                ex = xk - (xa + t * (xb - xa))
                ey = yk - (ya + t * (yb - ya))
                dev = max(dev, ex * ex + ey * ey)
            if dev > best:
                best, where = dev, k
        return math.sqrt(best), where

    keep = {0, n - 1}
    todo = [(0, n - 1)]
    while todo:
        a, b = todo.pop()
        if b - a < 2:
            continue
        dev, k = worst(a, b)
        if dev > tolerance_cm:
            keep.add(k)
            todo += [(a, k), (k, b)]
    return sorted(keep)


class Plan:
    """What will be built: the kept stations, their outlines, and notes."""

    def __init__(self, zs, outlines, total, opened, notes):
        self.zs = zs
        self.outlines = outlines
        self.used = len(zs)
        self.total = total
        self.opened = opened        # stations whose trailing edge had to be opened
        self.notes = notes


def plan_blade(blade, te_gap_cm, tolerance_cm, start_at_zero):
    st = sorted(blade.stations, key=lambda s: s.pos)
    for a, b in zip(st, st[1:]):
        if b.pos - a.pos < 1e-6:
            raise ValueError(f'Two stations sit at the same radius ({a.pos * 10:.2f} mm).')
    for s in st:
        if s.chord <= 0:
            raise ValueError(f'The station at {s.pos * 10:.1f} mm has no chord.')
    shift = st[0].pos if start_at_zero else 0.0
    zs, outlines, opened = [], [], 0
    for s in st:
        pts, was_opened = station_outline(s, blade.outline, te_gap_cm)
        zs.append(s.pos - shift)
        outlines.append(pts)
        opened += was_opened
    keep = thin_stations(zs, outlines, tolerance_cm)
    notes = list(blade.notes)
    if len({len(o) for o in outlines}) != 1:
        notes.append('The section outlines have different point counts, so no stations were '
                     'left out. The loft may twist between them.')
    return Plan([zs[i] for i in keep], [outlines[i] for i in keep], len(st), opened, notes)


def edge_points(outline):
    """(leading edge, middle of the trailing edge) of one placed outline. The
    leading edge is the point farthest from the trailing edge."""
    te = ((outline[0][0] + outline[-1][0]) / 2.0, (outline[0][1] + outline[-1][1]) / 2.0)
    le = max(outline, key=lambda p: (p[0] - te[0]) ** 2 + (p[1] - te[1]) ** 2)
    return le, te


def describe(plan, te_gap_cm):
    lines = [f'{plan.used} of {plan.total} stations used (the rest lie within the tolerance).',
             f'Blade length {(plan.zs[-1] - plan.zs[0]) * 10:.1f} mm.']
    if plan.opened:
        lines.append(f'Trailing edge opened to {max(te_gap_cm, MIN_TE_GAP_CM) * 10:.2f} mm '
                     f'on {plan.opened} of {plan.total} stations.')
    return lines + plan.notes


# ============================================================== parts for the printer
#
# Everything below is worked out in the blade's own frame: root to tip along +Z,
# rotor axis along Y, wind from -Y. Lengths in cm.

def _inside(outline, x, y):
    hit = False
    for (x0, y0), (x1, y1) in zip(outline, outline[1:] + outline[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


def _clearance(outline, x, y):
    """Distance from a point to the outline; negative when it lies outside."""
    best = float('inf')
    for (x0, y0), (x1, y1) in zip(outline, outline[1:] + outline[:1]):
        dx, dy = x1 - x0, y1 - y0
        n = dx * dx + dy * dy
        t = max(0.0, min(1.0, ((x - x0) * dx + (y - y0) * dy) / n)) if n else 0.0
        best = min(best, math.hypot(x0 + t * dx - x, y0 + t * dy - y))
    return best if _inside(outline, x, y) else -best


def outline_at(plan, z):
    """The blade's outline at height z, blended between the stations around it."""
    for i, (za, zb) in enumerate(zip(plan.zs, plan.zs[1:])):
        if za <= z <= zb:
            a, b, t = plan.outlines[i], plan.outlines[i + 1], (z - za) / (zb - za)
            if len(a) != len(b):
                raise ValueError('The section outlines have different point counts, so the '
                                 'place for the pins cannot be worked out.')
            return [(xa + t * (xb - xa), ya + t * (yb - ya)) for (xa, ya), (xb, yb) in zip(a, b)]
    raise ValueError('The cut lies outside the blade.')


def find_pins(plan, z, diameter, depth):
    """Centres of one or two pin holes across the cut at z, as far apart as the
    blade allows. The holes run along Z while the blade twists and tapers, so the
    wall is checked at the cut and at both ends of the holes."""
    sections = [outline_at(plan, z + d) for d in (0.0, -depth, depth)]
    here = sections[0]
    le, te = edge_points(here)
    ux, uy = te[0] - le[0], te[1] - le[1]
    good, best = [], 0.0
    for k in range(2, 99):
        px, py = le[0] + ux * k / 100.0, le[1] + uy * k / 100.0
        # where the line across the chord at this point meets the outline
        cuts = []
        for (x0, y0), (x1, y1) in zip(here, here[1:] + here[:1]):
            a, b = (x0 - px) * ux + (y0 - py) * uy, (x1 - px) * ux + (y1 - py) * uy
            if (a > 0) != (b > 0):
                t = a / (a - b)
                cuts.append((x0 + t * (x1 - x0), y0 + t * (y1 - y0)))
        if len(cuts) != 2:
            continue
        c = ((cuts[0][0] + cuts[1][0]) / 2.0, (cuts[0][1] + cuts[1][1]) / 2.0)
        room = min(_clearance(o, *c) for o in sections)
        best = max(best, room)
        if room >= diameter / 2.0 + PIN_WALL:
            good.append(c)
    if not good:
        fits = max(0.0, 2.0 * (best - PIN_WALL) - PIN_PLAY)
        raise ValueError(f'The pins are too thick for the blade at the cut: at most {fits * 10:.1f} mm '
                         f'fits there. Use thinner or shorter pins, or cut closer to the root.')
    a, b = good[0], good[-1]
    if math.dist(a, b) < 2.0 * diameter:
        return [good[len(good) // 2]]
    return [a, b]


class Parts:
    """The extra work after the loft. None where something was not asked for."""

    def __init__(self):
        self.cut = self.pins = self.pin_diameter = self.pin_depth = None
        self.foot = None
        self.copies = 1
        self.notes = []


class Hub:
    """The hub for a number of blades, and the root of the blade in it. `screw` is
    None when the dome holds it together."""

    def __init__(self, root, blades, shaft, screw=None):
        low, high = HUB_BLADES
        if not low <= blades <= high:
            raise ValueError(f'The standard hub takes {low} to {high} blades, not {blades}.')
        if root < ROOT - 1e-6:
            raise ValueError(f'The blade must begin {ROOT * 10:.0f} mm from the rotor centre.')
        if not 0.2 <= shaft <= 1.5:
            raise ValueError('The shaft hole must be between 2 and 15 mm.')
        half = math.pi / blades
        # from the clamping screw to the nearest corner of a pocket
        near = math.dist((SCREW_CIRCLE * math.cos(half), SCREW_CIRCLE * math.sin(half)),
                         (PLATE_TOP, POCKET[0] / 2.0)) if blades > 2 else 9.0
        self.screw_hole = screw + SCREW_PLAY if screw is not None else None
        if screw is not None and (not 0.2 <= screw <= 0.5 or
                                  self.screw_hole / 2.0 + 0.2 > min(near, HUB_RADIUS - SCREW_CIRCLE)):
            raise ValueError('The clamping screws must be between M2 and M5.')
        self.root, self.blades, self.shaft = root, blades, shaft


def plan_parts(plan, o, blades):
    """What to make besides the blade itself. Raises ValueError when it does not fit."""
    p = Parts()
    if o['split']:
        root, tip = plan.zs[0], plan.zs[-1]
        p.cut = root + (o['cut_at'] if o['cut_at'] > 0 else (tip - root) / 2.0)
        p.pin_diameter, p.pin_depth = o['pin'] + PIN_PLAY, o['pin_depth']
        if o['pin'] < 0.1 or p.pin_depth < 0.2:
            raise ValueError('The pins must be at least 1 mm thick and go at least 2 mm into each part.')
        if not root + p.pin_depth + 0.2 < p.cut < tip - p.pin_depth - 0.2:
            raise ValueError(f'The cut is too close to an end of the blade: the pins go '
                             f'{p.pin_depth * 10:.0f} mm into each part.')
        p.pins = find_pins(plan, p.cut, p.pin_diameter, p.pin_depth)
        p.notes.append(f'Split {(p.cut - root) * 10:.0f} mm from the root, with {len(p.pins)} pin hole(s) '
                       f'of {p.pin_diameter * 10:.1f} x {p.pin_depth * 10:.0f} mm in each part.')
        if len(p.pins) == 1:
            p.notes.append('Only one pin fits, so it does not stop the outer part from turning. '
                           'Line it up by hand, or use thinner pins.')
    if o['foot']:
        p.foot = Hub(plan.zs[0], blades, o['shaft'], o['screw'] if o['screws'] else None)
        p.notes.append(f'Standard foot, and a two-part hub {HUB_RADIUS * 20:.0f} mm across for {blades} blades.')
        p.notes.append(f'{blades} screws M{o["screw"] * 10:g} x 45 with nuts clamp the hub.' if o['screws'] else
                       'The dome screws onto the hub and squeezes the feet. No metal screws hold the blades.')
    if o['rotor']:
        if plan.zs[0] <= 0.1:
            raise ValueError('The blade starts at the rotor centre, so the blades would run into each other.')
        p.copies = blades
        p.notes.append(f'{blades} blades round the Y axis.')
        def lean(pick):
            return pick(math.atan2(x, z) for z, out in zip(plan.zs, plan.outlines) for x, _ in out)
        if blades > 1 and lean(max) - lean(min) > 2.0 * math.pi / blades:
            p.notes.append('The blades are wide at the root: check that they do not touch each other.')
    return p


# ============================================================================ Fusion

def _name(entity, name):
    """Naming is cosmetic; never let it stop an import."""
    try:
        entity.name = name
    except Exception:
        pass


def _progress(dialog, value, message):
    if dialog:
        dialog.progressValue = value
        dialog.message = message
        adsk.doEvents()


class Shop:
    """Sketch-and-extrude helpers that remember what to hide afterwards."""

    def __init__(self, comp, name):
        self.comp, self.name = comp, name
        self.planes, self.sketches, self.notes = [], [], []
        # offsets from the XZ plane count along its normal, whichever way that points
        self.up = 1.0 if comp.xZConstructionPlane.geometry.normal.y > 0 else -1.0

    def offset(self, base, distance, label):
        if abs(distance) < 1e-9:
            return base
        pin = self.comp.constructionPlanes.createInput()
        pin.setByOffset(base, adsk.core.ValueInput.createByReal(distance))
        return self._plane(pin, label)

    def _plane(self, pin, label):
        plane = self.comp.constructionPlanes.add(pin)
        _name(plane, f'{self.name} {label}')
        self.planes.append(plane)
        return plane

    def level(self, z, label):
        return self.offset(self.comp.xYConstructionPlane, z, label)

    def across(self, y, label):
        return self.offset(self.comp.xZConstructionPlane, y * self.up, label)

    def draw(self, plane, label, circles=(), boxes=()):
        """A sketch of separate circles (centre, radius) and straight-sided
        boxes, all given in model space. Returns its profiles."""
        sketch = self.comp.sketches.add(plane)
        _name(sketch, f'{self.name} {label}')
        self.sketches.append(sketch)
        here = lambda p: sketch.modelToSketchSpace(adsk.core.Point3D.create(*p))
        sketch.isComputeDeferred = True
        for centre, radius in circles:
            sketch.sketchCurves.sketchCircles.addByCenterRadius(here(centre), radius)
        lines = sketch.sketchCurves.sketchLines
        for corners in boxes:
            first = line = lines.addByTwoPoints(here(corners[0]), here(corners[1]))
            for corner in corners[2:]:
                line = lines.addByTwoPoints(line.endSketchPoint, here(corner))
            lines.addByTwoPoints(line.endSketchPoint, first.startSketchPoint)
        sketch.isComputeDeferred = False
        want = len(circles) + len(boxes)
        if sketch.profiles.count != want:
            raise RuntimeError(f'The sketch "{label}" gave {sketch.profiles.count} closed regions '
                               f'instead of {want}.')
        found = adsk.core.ObjectCollection.create()
        for i in range(want):
            found.add(sketch.profiles.item(i))
        return found

    def extrude(self, profiles, distance, cut=None, both_ways=False):
        """A new body, or a cut in the bodies in `cut` and nothing else in the
        design. `distance` is signed along the sketch's normal, or the full
        length when it goes both ways."""
        ops = adsk.fusion.FeatureOperations
        extrudes = self.comp.features.extrudeFeatures
        ein = extrudes.createInput(profiles, ops.CutFeatureOperation if cut else ops.NewBodyFeatureOperation)
        if both_ways:
            ein.setSymmetricExtent(adsk.core.ValueInput.createByReal(distance), True)
        else:
            way = adsk.fusion.ExtentDirections
            ein.setOneSideExtent(
                adsk.fusion.DistanceExtentDefinition.create(adsk.core.ValueInput.createByReal(abs(distance))),
                way.PositiveExtentDirection if distance > 0 else way.NegativeExtentDirection)
        if cut:
            ein.participantBodies = list(cut)
        feature = extrudes.add(ein)
        return None if cut else feature.bodies.item(0)

    def join(self, body, others):
        return self._combine(body, others, adsk.fusion.FeatureOperations.JoinFeatureOperation, False)

    def subtract(self, body, others, keep):
        return self._combine(body, others, adsk.fusion.FeatureOperations.CutFeatureOperation, keep)

    def _combine(self, body, others, operation, keep):
        name = body.name
        tools = adsk.core.ObjectCollection.create()
        for other in others:
            tools.add(other)
        cin = self.comp.features.combineFeatures.createInput(body, tools)
        cin.operation = operation
        cin.isKeepToolBodies = keep
        feature = self.comp.features.combineFeatures.add(cin)
        if not body.isValid:
            # Fusion replaced the body: it is the one that carries on its name
            left = [feature.bodies.item(i) for i in range(feature.bodies.count)]
            body = next((b for b in left if b.name == name), left[0])
        return body

    def outline(self, plane, points, label):
        """A closed outline drawn like a blade section; returns its profile."""
        sketch = self.comp.sketches.add(plane)
        _name(sketch, f'{self.name} {label}')
        self.sketches.append(sketch)
        sketch.isComputeDeferred = True
        pts = adsk.core.ObjectCollection.create()
        for x, y in points:
            pts.add(adsk.core.Point3D.create(x, y, 0))
        spline = sketch.sketchCurves.sketchFittedSplines.add(pts)
        sketch.sketchCurves.sketchLines.addByTwoPoints(spline.startSketchPoint, spline.endSketchPoint)
        sketch.isComputeDeferred = False
        if sketch.profiles.count != 1:
            raise RuntimeError(f'The sketch "{label}" is not one closed region.')
        return sketch.profiles.item(0)

    def loft(self, profiles):
        lofts = self.comp.features.loftFeatures
        lin = lofts.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        for profile in profiles:
            lin.loftSections.add(profile)
        lin.isSolid = True
        return lofts.add(lin).bodies.item(0)

    def cone(self, plane, z, r0, height, r1, label):
        """From radius r0 at z (where `plane` lies) to r1, `height` further out."""
        first = self.draw(plane, label, circles=[((0.0, 0.0, z), r0)])
        end = self.level(z + height, label)
        second = self.draw(end, f'{label} end', circles=[((0.0, 0.0, z + height), r1)])
        return self.loft([first.item(0), second.item(0)])

    def threaded(self, y, length, label):
        """A cylinder on the rotor axis with a real thread, from y and forwards."""
        profiles = self.draw(self.across(y, label), label, circles=[((0.0, y, 0.0), THREAD_RADIUS)])
        body = self.extrude(profiles, -self.up * length)
        side = max((body.faces.item(i) for i in range(body.faces.count)), key=lambda f: f.area
                   if f.geometry.surfaceType == adsk.core.SurfaceTypes.CylinderSurfaceType else 0.0)
        faces = adsk.core.ObjectCollection.create()
        faces.add(side)
        threads = self.comp.features.threadFeatures
        tin = threads.createInput(faces, threads.createThreadInfo(False, *THREAD))
        tin.isModeled = True
        tin.isFullLength = True
        threads.add(tin)
        return body

    def widen(self, body, factor):
        """Scale away from the rotor axis, not along it, so a thread keeps its pitch."""
        by = adsk.core.ValueInput.createByReal
        what = adsk.core.ObjectCollection.create()
        what.add(body)
        scales = self.comp.features.scaleFeatures
        sin = scales.createInput(what, self.comp.originConstructionPoint, by(1.0))
        sin.setToNonUniform(by(factor), by(1.0), by(factor))
        scales.add(sin)

    def turn(self, curve, label):
        """The area between a curve of (radius, y) points and the rotor axis, turned
        into a solid. The curve begins on the axis; its end is joined to the axis."""
        sketch = self.comp.sketches.add(self.comp.xYConstructionPlane)
        _name(sketch, f'{self.name} {label}')
        self.sketches.append(sketch)
        sketch.isComputeDeferred = True
        pts = adsk.core.ObjectCollection.create()
        for x, y in curve:
            pts.add(adsk.core.Point3D.create(x, y, 0))
        spline = sketch.sketchCurves.sketchFittedSplines.add(pts)
        lines = sketch.sketchCurves.sketchLines
        base = lines.addByTwoPoints(spline.endSketchPoint, adsk.core.Point3D.create(0, curve[-1][1], 0))
        lines.addByTwoPoints(base.endSketchPoint, spline.startSketchPoint)
        sketch.isComputeDeferred = False
        if sketch.profiles.count != 1:
            raise RuntimeError(f'The sketch "{label}" is not one closed region.')
        revolves = self.comp.features.revolveFeatures
        rin = revolves.createInput(sketch.profiles.item(0), self.comp.yConstructionAxis,
                                   adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
        rin.setAngleExtent(False, adsk.core.ValueInput.createByReal(2.0 * math.pi))
        return revolves.add(rin).bodies.item(0)

    def around(self, bodies, count):
        """Copies of the bodies round the rotor axis; returns what Fusion reports."""
        group = adsk.core.ObjectCollection.create()
        for b in bodies:
            group.add(b)
        patterns = self.comp.features.circularPatternFeatures
        pin = patterns.createInput(group, self.comp.yConstructionAxis)
        pin.quantity = adsk.core.ValueInput.createByReal(count)
        pin.totalAngle = adsk.core.ValueInput.createByReal(2.0 * math.pi)
        pin.isSymmetric = False
        feature = patterns.add(pin)
        return [feature.bodies.item(i) for i in range(feature.bodies.count)]


def _round_y(x, y, z, angle):
    """The point turned about the rotor axis."""
    c, s = math.cos(angle), math.sin(angle)
    return x * c + z * s, y, z * c - x * s


def _box(width, height, z, corner=0.0):
    w, h, c = width / 2.0, height / 2.0, corner
    if not c:
        return [(-w, -h, z), (w, -h, z), (w, h, z), (-w, h, z)]
    return [(x, y, z) for x, y in ((c - w, -h), (w - c, -h), (w, c - h), (w, h - c),
                                   (w - c, h), (c - w, h), (-w, h - c), (-w, c - h))]


def round_outline(outline, radius):
    """A circle with one point for each point of the outline, starting in the
    direction of its trailing edge, so a loft between the two does not twist."""
    steps = [math.dist(a, b) for a, b in zip(outline, outline[1:])]
    whole = sum(steps) + math.dist(outline[-1], outline[0])
    _, te = edge_points(outline)
    start, run, out = math.atan2(te[1], te[0]), 0.5 * math.dist(outline[-1], outline[0]), []
    for step in [0.0] + steps:
        run += step
        a = start + 2.0 * math.pi * run / whole
        out.append((radius * math.cos(a), radius * math.sin(a)))
    return out


def add_foot(shop, body, outline, root):
    """The standard foot under a blade that begins at `root`."""
    top = shop.level(PLATE_TOP, 'foot')
    plate = shop.extrude(shop.draw(top, 'foot plate', boxes=[_box(*PLATE, PLATE_TOP, PLATE_CORNER)]),
                         PLATE_BOTTOM - PLATE_TOP)
    neck = shop.extrude(shop.draw(top, 'neck', circles=[((0.0, 0.0, PLATE_TOP), NECK_RADIUS)]),
                        NECK_TOP - PLATE_TOP)
    collar = shop.cone(top, PLATE_TOP, NECK_RADIUS + COLLAR, COLLAR, NECK_RADIUS, 'collar')
    foot = shop.join(neck, [plate, collar])
    # neck and collar no thicker along the shaft than the plate
    h = PLATE[1] / 2.0
    sides = [[(-2.2, a, PLATE_TOP), (2.2, a, PLATE_TOP), (2.2, b, PLATE_TOP), (-2.2, b, PLATE_TOP)]
             for a, b in ((-h - 0.5, -h), (h, h + 0.5))]
    shop.extrude(shop.draw(top, 'foot sides', boxes=sides), NECK_TOP - PLATE_TOP, cut=[foot])
    low, high = shop.level(NECK_TOP, 'neck'), shop.level(root, 'root')
    try:
        # just inside the flat sides, so nothing sticks out in the hub's bore
        shoulder = shop.loft([shop.outline(low, round_outline(outline, PLATE[1] / 2.0 - 0.01), 'shoulder'),
                              shop.outline(high, outline, 'root')])
    except RuntimeError:
        shop.notes.append('Fusion could not blend the neck into the blade, so there is a round plate '
                          'between them instead.')
        shoulder = shop.extrude(shop.draw(high, 'root plate', circles=[((0.0, 0.0, root), 2.0)]),
                                NECK_TOP - root)
    return shop.join(body, [foot, shoulder])


def build_hub(shop, hub):
    """Back half (with the pillar and the generator's bolts), front half, and the
    dome, which is None when screws hold the hub together."""
    up, n = shop.up, hub.blades
    back = shop.extrude(shop.draw(shop.across(HUB_HALF, 'hub back'), 'hub back',
                                  circles=[((0.0, HUB_HALF, 0.0), HUB_RADIUS)]), -up * (HUB_HALF - HUB_GAP))
    pillar = shop.extrude(shop.draw(shop.across(0.5, 'pillar'), 'pillar',
                                    circles=[((0.0, 0.5, 0.0), PILLAR_RADIUS)]), -up * (0.5 + HUB_HALF - (0.0 if hub.screw_hole else THREAD_BELOW)))
    thread = [] if hub.screw_hole else [shop.threaded(THREAD_BELOW - HUB_HALF, THREAD_BELOW + THREAD_ABOVE, 'thread')]
    back = shop.join(back, [pillar] + thread)
    front = shop.extrude(shop.draw(shop.across(-HUB_GAP, 'hub front'), 'hub front',
                                   circles=[((0.0, -HUB_GAP, 0.0), HUB_RADIUS)]), -up * (HUB_HALF - HUB_GAP))

    # the space one blade foot needs, copied to every blade and cut from both halves
    lip = shop.level(PLATE_TOP, 'pocket')
    pocket = shop.extrude(shop.draw(lip, 'pocket', boxes=[_box(*POCKET, PLATE_TOP)]), POCKET_BOTTOM - PLATE_TOP)
    bore = shop.extrude(shop.draw(lip, 'bore', circles=[((0.0, 0.0, PLATE_TOP), BORE_RADIUS)]),
                        HUB_RADIUS + 0.2 - PLATE_TOP)
    mouth = shop.cone(lip, PLATE_TOP, BORE_RADIUS + MOUTH, MOUTH, BORE_RADIUS, 'mouth')
    # not wider along the shaft than the pocket: that would eat into the hub's outer walls
    h = POCKET[1] / 2.0
    sides = [[(-2.2, a, PLATE_TOP), (2.2, a, PLATE_TOP), (2.2, b, PLATE_TOP), (-2.2, b, PLATE_TOP)]
             for a, b in ((-h - 0.5, -h), (h, h + 0.5))]
    shop.extrude(shop.draw(lip, 'mouth sides', boxes=sides), MOUTH, cut=[mouth])
    space = shop.join(bore, [pocket, mouth])
    # the copies all reach further down than the first, which points straight up
    spaces = [space] + [b for b in shop.around([space], n) if b.boundingBox.minPoint.z < POCKET_BOTTOM - 0.1]
    if len(spaces) != n:
        raise RuntimeError(f'Fusion made {len(spaces)} pockets instead of {n}.')
    back = shop.subtract(back, spaces, keep=True)
    front = shop.subtract(front, spaces, keep=False)

    xz, through = shop.comp.xZConstructionPlane, 2.0 * (HUB_HALF + THREAD_ABOVE) + 0.4
    shop.extrude(shop.draw(xz, 'pillar hole', circles=[((0.0, 0.0, 0.0), PILLAR_HOLE)]),
                 through, cut=[front], both_ways=True)
    bolts = [((MOUNT_CIRCLE * x, 0.0, MOUNT_CIRCLE * z), MOUNT_HOLE / 2.0)
             for x, z in ((1, 0), (0, 1), (-1, 0), (0, -1))]
    shop.extrude(shop.draw(xz, 'shaft and bolts', circles=[((0.0, 0.0, 0.0), hub.shaft / 2.0)] + bolts),
                 through, cut=[back], both_ways=True)
    shop.extrude(shop.draw(shop.across(HUB_HALF, 'recess'), 'recess',
                           circles=[((0.0, HUB_HALF, 0.0), RECESS_RADIUS)]), -up * RECESS, cut=[back])
    if not hub.screw_hole:
        return back, front, build_dome(shop)
    screws = [(_round_y(0.0, 0.0, SCREW_CIRCLE, math.pi * (2 * k + 1) / n), hub.screw_hole / 2.0)
              for k in range(n)]
    shop.extrude(shop.draw(xz, 'clamping screws', circles=screws), through, cut=[back, front], both_ways=True)
    return back, front, None


def build_dome(shop):
    """The nut that holds the hub together. The same one for any number of blades."""
    dome = shop.turn([(x, -HUB_HALF - y) for x, y in DOME], 'dome')
    # begins where the pillar's thread does, so the two are drawn in mesh
    room = shop.threaded(THREAD_BELOW - HUB_HALF, THREAD_BELOW + DOME_ROOM, 'dome thread')
    shop.widen(room, THREAD_PLAY)
    dome = shop.subtract(dome, [room], keep=False)
    grips = [(_round_y(0.0, 0.0, GRIP_CIRCLE, 2.0 * math.pi * k / GRIPS), GRIP_RADIUS) for k in range(GRIPS)]
    shop.extrude(shop.draw(shop.comp.xZConstructionPlane, 'grips', circles=grips),
                 2.0 * (HUB_HALF + DOME[0][1]) + 0.4, cut=[dome], both_ways=True)
    return dome


def split_blade(shop, body, p):
    """The blade in two, root part first, with pin holes in both cut faces."""
    plane = shop.level(p.cut, 'cut')
    splits = shop.comp.features.splitBodyFeatures
    feature = splits.add(splits.createInput(body, plane, True))
    parts = [feature.bodies.item(i) for i in range(feature.bodies.count)]
    if len(parts) != 2:
        raise RuntimeError(f'Splitting the blade gave {len(parts)} parts instead of 2.')
    parts.sort(key=lambda b: b.boundingBox.minPoint.z)
    holes = shop.draw(plane, 'pins', circles=[((x, y, p.cut), p.pin_diameter / 2.0) for x, y in p.pins])
    shop.extrude(holes, 2.0 * p.pin_depth, cut=parts, both_ways=True)
    return parts


def add_parts(comp, body, p, outline, name, dialog=None):
    """Foot, hub, split and copies, in that order. Returns the Shop."""
    shop = Shop(comp, name)
    if p.foot:
        _progress(dialog, 9, 'Foot and hub...')
        body = add_foot(shop, body, outline, p.foot.root)
        _name(body, name)
        back, front, dome = build_hub(shop, p.foot)
        _name(back, f'Hub back, {p.foot.blades} blades')
        _name(front, f'Hub front, {p.foot.blades} blades')
        if dome:
            _name(dome, 'Hub dome')
    bodies = [body]
    if p.cut is not None:
        _progress(dialog, 9, 'Splitting the blade...')
        bodies = split_blade(shop, body, p)
        _name(bodies[0], f'{name} root part')
        _name(bodies[1], f'{name} tip part')
    if p.copies > 1:
        _progress(dialog, 9, 'Copying the blades...')
        shop.around(bodies, p.copies)
    return shop


def build_blade(design, comp, plan, name, guide_rails=False, center_mass=False, dialog=None, parts=None):
    """Sketches, construction planes, the loft and the parts asked for.
    Returns (body, summary lines)."""
    timeline = None
    if design.designType == adsk.fusion.DesignTypes.ParametricDesignType:
        timeline = design.timeline
        start = timeline.markerPosition

    planes, sketches = comp.constructionPlanes, comp.sketches
    xy = comp.xYConstructionPlane
    made_planes, made_sketches, profiles = [], [], []
    n = len(plan.zs)

    for i, (z, outline) in enumerate(zip(plan.zs, plan.outlines)):
        _progress(dialog, 1 + int(7 * i / n), f'Station {i + 1} of {n}...')
        if abs(z) < 1e-9:
            plane = xy
        else:
            pin = planes.createInput()
            pin.setByOffset(xy, adsk.core.ValueInput.createByReal(z))
            plane = planes.add(pin)
            _name(plane, f'{name} station {i + 1}')
            made_planes.append(plane)
        sketch = sketches.add(plane)
        _name(sketch, f'{name} station {i + 1}')
        made_sketches.append(sketch)

        sketch.isComputeDeferred = True
        pts = adsk.core.ObjectCollection.create()
        for x, y in outline:
            pts.add(adsk.core.Point3D.create(x, y, 0))
        spline = sketch.sketchCurves.sketchFittedSplines.add(pts)
        sketch.sketchCurves.sketchLines.addByTwoPoints(spline.startSketchPoint, spline.endSketchPoint)
        sketch.isComputeDeferred = False
        if sketch.profiles.count != 1:
            raise RuntimeError(f'Station {i + 1} (z = {z * 10:.1f} mm) gave {sketch.profiles.count} '
                               f'closed regions instead of one. Check the airfoil file.')
        profiles.append(sketch.profiles.item(0))

    _progress(dialog, 8, 'Lofting the blade...')
    lofts = comp.features.loftFeatures
    loft_in = lofts.createInput(adsk.fusion.FeatureOperations.NewBodyFeatureOperation)
    for profile in profiles:
        loft_in.loftSections.add(profile)
    loft_in.isSolid = True
    try:
        loft = lofts.add(loft_in)
    except RuntimeError as err:
        raise RuntimeError(f'Fusion could not loft through the {n} stations:\n{err}\n\n'
                           f'Try a larger "Trailing edge" or a larger "Tolerance" setting.')
    body = loft.bodies.item(0)
    _name(body, name)

    if guide_rails:
        guide = sketches.add(xy)
        _name(guide, f'{name} leading and trailing edge')
        le_pts, te_pts = adsk.core.ObjectCollection.create(), adsk.core.ObjectCollection.create()
        for z, outline in zip(plan.zs, plan.outlines):
            le, te = edge_points(outline)
            le_pts.add(adsk.core.Point3D.create(le[0], le[1], z))
            te_pts.add(adsk.core.Point3D.create(te[0], te[1], z))
        guide.sketchCurves.sketchFittedSplines.add(le_pts)
        guide.sketchCurves.sketchFittedSplines.add(te_pts).isConstruction = True

    summary = []
    if center_mass:
        _progress(dialog, 9, 'Moving the blade...')
        com = body.physicalProperties.centerOfMass
        lowest = body.boundingBox.minPoint.z
        move = adsk.core.Matrix3D.create()
        move.translation = adsk.core.Vector3D.create(-com.x, -com.y, -lowest)
        bodies = adsk.core.ObjectCollection.create()
        bodies.add(body)
        moves = comp.features.moveFeatures
        if hasattr(moves, 'createInput2'):
            move_in = moves.createInput2(bodies)
            move_in.defineAsFreeMove(move)
        else:
            move_in = moves.createInput(bodies, move)
        moves.add(move_in)
        summary.append('Moved so the centre of mass is on the Z axis and the root at Z = 0.')

    if parts:
        shop = add_parts(comp, body, parts, plan.outlines[0], name, dialog)
        summary += shop.notes
        made_sketches += shop.sketches
        made_planes += shop.planes

    for s in made_sketches:
        s.isLightBulbOn = False
    for p in made_planes:
        p.isLightBulbOn = False

    if timeline is not None and timeline.markerPosition - 1 > start:
        group = timeline.timelineGroups.add(start, timeline.markerPosition - 1)
        _name(group, f'YBlade: {name}')
    return body, summary


# ---------------------------------------------------------------------- command UI
#
# Fusion gives the labels about a third of the dialog's width and cuts off
# anything longer, so the labels are short and the explanations sit in the
# tooltips. File names are shown in text boxes across the full width instead of
# whole paths in narrow fields.

DIALOG_SIZE = (480, 780)
DIALOG_MIN_SIZE = (420, 520)

MAX_BLADES = 12

_files = {'blade': '', 'airfoil': ''}
_ui = {}                # the dialog's inputs by id, kept so nothing has to be looked up


def _esc(text):
    return html.escape(str(text), quote=False)


def _file_html(path, empty):
    if not path:
        return f'<i>{_esc(empty)}</i>'
    folder = os.path.basename(os.path.dirname(path)) or os.path.dirname(path)
    return f'<b>{_esc(os.path.basename(path))}</b><br>in folder {_esc(folder)}'


def _set_status(title, lines=()):
    body = ''.join(f'<br>&bull; {_esc(line)}' for line in lines)
    _ui['status'].formattedText = f'<b>{_esc(title)}</b>{body}'


def _options():
    unit = _ui['unit'].selectedItem.name
    return {
        'blade': _files['blade'],
        'airfoil': _files['airfoil'],
        'unit': None if unit == 'Auto' else unit,
        'te_gap': _ui['teGap'].value,          # cm
        'tolerance': _ui['tolerance'].value,   # cm
        'start_at_zero': _ui['startAtZero'].value,
        'center_mass': _ui['centerMass'].value,
        'guide_rails': _ui['guideRails'].value,
        'split': _ui['split'].value,
        'foot': _ui['foot'].value,
        'rotor': _ui['rotor'].value,
        'blades': _ui['blades'].value,
        'cut_at': _ui['cutAt'].value,
        'pin': _ui['pin'].value,
        'pin_depth': _ui['pinDepth'].value,
        'shaft': _ui['shaft'].value,
        'screws': _ui['screws'].value,
        'screw': _ui['screw'].value,
    }


def _prepare(o):
    """Everything worked out before Fusion is touched: (blade, plan, parts, notes).
    The hub is at the origin, so a foot or a rotor keeps the blade's real radius."""
    in_place = o['foot'] or o['rotor']
    blade = load_blade(o['blade'], o['airfoil'], o['unit'])
    plan = plan_blade(blade, o['te_gap'], o['tolerance'], o['start_at_zero'] and not in_place)
    moved = 0.0
    if o['foot'] and plan.zs[0] < ROOT - 1e-6:
        moved = ROOT - plan.zs[0]
        plan.zs = [z + moved for z in plan.zs]
    parts = plan_parts(plan, o, o['blades'])
    notes = describe(plan, o['te_gap']) + parts.notes
    if moved > 0.005:
        notes.append(f'The blade sits {moved * 10:.0f} mm further out than designed, because the hub is '
                     f'{ROOT * 10:.0f} mm to the blade root. Design it with a hub radius of '
                     f'{ROOT * 10:.0f} mm to get the twist exactly right.')
    if in_place and o['start_at_zero'] and not moved:
        notes.append('The blade keeps its real distance from the centre, so it fits the hub.')
    if o['center_mass'] and (in_place or o['split']):
        notes.append('"Centre mass on Z" is not used together with split, foot or rotor.')
    return blade, plan, parts, notes


def _moves_mass(o):
    return o['center_mass'] and not (o['foot'] or o['rotor'] or o['split'])


def _refresh():
    """Show the chosen files and what will be built, before Import is pressed."""
    o = _options()
    is_json = o['blade'].lower().endswith('.json')
    _ui['bladeFile'].formattedText = _file_html(o['blade'], 'No blade file chosen yet.')
    _ui['airfoilFile'].formattedText = _file_html(o['airfoil'], 'No airfoil file chosen yet.')
    for iid in ('airfoilBrowse', 'airfoilFile'):
        _ui[iid].isVisible = not is_json        # a .json carries its own airfoil
    if not o['blade']:
        _set_status('Choose a blade file.',
                    ['QBlade: the blade (.bld), then its airfoil (.afl).',
                     'QBlade esay / Vindmølle Designer: the .json export alone.'])
        return
    if not is_json and not o['airfoil']:
        _set_status('Now choose the airfoil file (.afl) the blade uses.')
        return
    try:
        blade, _, _, notes = _prepare(o)
        _set_status(f'Ready to import "{blade.name}"', notes)
    except Exception as err:
        _set_status('Problem with the file:', [str(err)])


def _browse(ui, title, file_filter):
    global _last_folder
    dlg = ui.createFileDialog()
    dlg.isMultiSelectEnabled = False
    dlg.title = title
    dlg.filter = file_filter
    if _last_folder:
        dlg.initialDirectory = _last_folder
    if dlg.showOpen() != adsk.core.DialogResults.DialogOK:
        return None
    _last_folder = os.path.dirname(dlg.filename)
    return dlg.filename


def _use_blade_count(path):
    """Set "Blades" to what the file says. A file that cannot be read is
    reported by _refresh."""
    try:
        blades = load_blade(path).blades if path.lower().endswith('.json') else None
    except Exception:
        return
    if blades and 1 < blades <= MAX_BLADES:
        _ui['blades'].value = blades


class ExecuteHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        app = adsk.core.Application.get()
        ui = app.userInterface
        dialog = None
        try:
            # Fetched here, not when the script started: the user may have
            # switched documents in between.
            design = adsk.fusion.Design.cast(app.activeProduct)
            if not design:
                raise RuntimeError('Open a design (the Design workspace) first.')
            o = _options()
            dialog = ui.createProgressDialog()
            dialog.isCancelButtonShown = False
            dialog.show('YBlade', 'Reading the files...', 0, 10)
            blade, plan, parts, notes = _prepare(o)
            body, extra = build_blade(design, design.activeComponent, plan, blade.name,
                                      o['guide_rails'], _moves_mass(o), dialog, parts)
            dialog.hide()
            dialog = None
            ui.messageBox('\n'.join([f'Blade "{blade.name}" created.', '']
                                    + ['- ' + line for line in notes + extra]),
                          'YBlade v' + VERSION)
        except Exception as err:
            if dialog:
                dialog.hide()
            ui.messageBox(f'Import failed:\n\n{err}', 'YBlade v' + VERSION)


class InputChangedHandler(adsk.core.InputChangedEventHandler):
    def notify(self, args):
        ui = adsk.core.Application.get().userInterface
        try:
            changed = args.input
            if changed.id in ('status', 'bladeFile', 'airfoilFile'):
                return
            if changed.id == 'bladeBrowse':
                changed.value = False   # a button: reset it, whatever Fusion set it to
                path = _browse(ui, 'Blade file (.bld or .json)',
                               'Blade files (*.bld *.json);;All files (*.*)')
                if path:
                    _files['blade'] = path
                    _use_blade_count(path)
            elif changed.id == 'airfoilBrowse':
                changed.value = False
                path = _browse(ui, 'Airfoil file (.afl)',
                               'Airfoil files (*.afl *.dat *.txt);;All files (*.*)')
                if path:
                    _files['airfoil'] = path
            _refresh()
        except Exception:
            ui.messageBox(traceback.format_exc(), 'YBlade v' + VERSION)


class ValidateHandler(adsk.core.ValidateInputsEventHandler):
    def notify(self, args):
        blade = _files['blade']
        args.areInputsValid = bool(blade) and (blade.lower().endswith('.json') or bool(_files['airfoil']))


class DestroyHandler(adsk.core.CommandEventHandler):
    def notify(self, args):
        adsk.terminate()            # the script set autoTerminate(False), so it ends itself here


def _tip(item, short, long=''):
    item.tooltip = short
    if long:
        item.tooltipDescription = long
    return item


class CreatedHandler(adsk.core.CommandCreatedEventHandler):
    def notify(self, args):
        ui = adsk.core.Application.get().userInterface
        try:
            cmd = args.command
            for event, handler in ((cmd.execute, ExecuteHandler()),
                                   (cmd.inputChanged, InputChangedHandler()),
                                   (cmd.validateInputs, ValidateHandler()),
                                   (cmd.destroy, DestroyHandler())):
                event.add(handler)
                handlers.append(handler)

            cmd.okButtonText = 'Import'
            try:
                cmd.setDialogInitialSize(*DIALOG_SIZE)
                cmd.setDialogMinimumSize(*DIALOG_MIN_SIZE)
            except Exception:
                pass                # older Fusion: default size

            _files.update(blade='', airfoil='')
            _ui.clear()
            inputs = cmd.commandInputs

            def keep(item):
                _ui[item.id] = item
                return item

            def text_box(parent, iid, rows):
                box = keep(parent.addTextBoxCommandInput(iid, '', '', rows, True))
                box.isFullWidth = True
                return box

            def button(parent, iid, label, tip, long):
                btn = keep(parent.addBoolValueInput(iid, label, False, '', False))
                btn.isFullWidth = True
                return _tip(btn, tip, long)

            files = inputs.addGroupCommandInput('files', 'Files')
            files.isExpanded = True
            f = files.children
            button(f, 'bladeBrowse', 'Choose blade file...', 'Blade file',
                   'A QBlade blade file (.bld), or a .json exported by QBlade esay / '
                   'Vindmølle Designer (which also holds the airfoil).')
            text_box(f, 'bladeFile', 2)
            button(f, 'airfoilBrowse', 'Choose airfoil file...', 'Airfoil file',
                   'The airfoil (.afl) the QBlade blade uses. QBlade: Airfoil Design, '
                   'select the airfoil, Export. Not needed for a .json file.')
            text_box(f, 'airfoilFile', 2)

            settings = inputs.addGroupCommandInput('settings', 'Settings')
            settings.isExpanded = True
            s = settings.children
            _tip(keep(s.addValueInput('teGap', 'Trailing edge', 'mm',
                                      adsk.core.ValueInput.createByString('0.5 mm'))),
                 'Minimum trailing edge thickness',
                 'The trailing edge is opened to at least this thickness. A sharp edge '
                 'cannot be lofted or printed; 0.5 mm suits a 0.4 mm nozzle.')
            _tip(keep(s.addValueInput('tolerance', 'Tolerance', 'mm',
                                      adsk.core.ValueInput.createByString('0.05 mm'))),
                 'Station tolerance',
                 'A station is left out when the blade would move less than this without it. '
                 '0 keeps every station.')
            unit = keep(s.addDropDownCommandInput('unit', 'Units',
                                                  adsk.core.DropDownStyles.TextListDropDownStyle))
            for label in ('Auto', 'Meter', 'Decimeter', 'Centimeter', 'Millimeter'):
                unit.listItems.add(label, label == 'Auto')
            _tip(unit, 'Units in the file',
                 'Auto: metres for QBlade files, the "units" field for .json files. '
                 'Choose a unit only if your file uses something else.')
            _tip(keep(s.addBoolValueInput('startAtZero', 'Root at Z = 0', True, '', True)),
                 'Start the blade at Z = 0',
                 'Untick to keep the blade at its real distance from the rotor centre, '
                 'e.g. to pattern three blades around the Y axis.')
            _tip(keep(s.addBoolValueInput('centerMass', 'Centre mass on Z', True, '', False)),
                 'Centre of mass on the Z axis',
                 'Moves the finished blade so its centre of mass is on the Z axis and the root at Z = 0.')
            _tip(keep(s.addBoolValueInput('guideRails', 'Edge sketches', True, '', False)),
                 'Sketch the leading and trailing edge',
                 'Draws the leading edge (solid) and the trailing edge (dashed) as splines, '
                 'handy for modelling a tip or a root fitting.')

            build = inputs.addGroupCommandInput('build', 'Print and rotor')
            build.isExpanded = True
            b = build.children

            def check(iid, label, tip, long):
                _tip(keep(b.addBoolValueInput(iid, label, True, '', False)), tip, long)

            def length(parent, iid, label, default, tip, long):
                _tip(keep(parent.addValueInput(iid, label, 'mm',
                                               adsk.core.ValueInput.createByString(default))), tip, long)

            check('split', 'Split in two', 'Split the blade for the printer',
                  'Cuts the blade across and makes holes for dowel pins in both cut faces.')
            check('foot', 'Foot and hub', 'The standard foot, and the hub it fits',
                  'Every blade gets the same foot, so blades of any size fit the same hub. The hub is '
                  'two halves that close round the feet, and a dome that screws on and squeezes them. '
                  'Print the halves once per number of blades (2 to 5). The dome fits them all.')
            check('rotor', 'Whole rotor', 'All the blades round the hub',
                  'Copies the blade round the Y axis, to check that everything fits together. '
                  'Print one set of blade parts as many times as there are blades.')
            check('screws', 'Metal screws', 'Clamp the hub with screws instead of the dome',
                  'Makes holes for one screw between each pair of blades, and no thread or dome.')
            _tip(keep(b.addIntegerSpinnerCommandInput('blades', 'Blades', 2, MAX_BLADES, 1, 3)),
                 'Number of blades', 'Read from a .json file; set it yourself for a QBlade file.')

            measures = inputs.addGroupCommandInput('measures', 'Measures')
            measures.isExpanded = False
            m = measures.children
            length(m, 'cutAt', 'Cut at', '0 mm', 'Where the blade is split',
                   'Distance from the blade root. 0 cuts it in the middle.')
            length(m, 'pin', 'Pin diameter', '3 mm', 'Diameter of the dowel pins',
                   'The holes are made 0.2 mm wider.')
            length(m, 'pinDepth', 'Pin depth', '15 mm', 'Depth of the pin holes in each part',
                   'The pins must be a little shorter than twice this.')
            length(m, 'shaft', 'Shaft diameter', '8.4 mm', 'Diameter of the shaft hole in the hub',
                   'Measure your shaft, and add the play your printer needs (often 0.2 mm).')
            length(m, 'screw', 'Screw diameter', '4 mm', 'Only with Metal screws ticked',
                   'One between each pair of blades, with nuts. 4 mm means M4. The holes are 0.4 mm wider.')

            preview = inputs.addGroupCommandInput('preview', 'What will be built')
            preview.isExpanded = True
            text_box(preview.children, 'status', 12)
            _refresh()
        except Exception:
            ui.messageBox(traceback.format_exc(), 'YBlade v' + VERSION)


def run(context):
    ui = None
    try:
        ui = adsk.core.Application.get().userInterface
        old = ui.commandDefinitions.itemById(CMD_ID)
        if old:
            old.deleteMe()          # left over from a run that did not end cleanly
        cmd_def = ui.commandDefinitions.addButtonDefinition(
            CMD_ID, CMD_NAME, 'Import a wind turbine blade, ready to print.', './resources')
        on_created = CreatedHandler()
        cmd_def.commandCreated.add(on_created)
        handlers.append(on_created)
        cmd_def.execute()
        adsk.autoTerminate(False)   # keep the script alive until the dialog closes
    except Exception:
        if ui:
            ui.messageBox(traceback.format_exc(), 'YBlade v' + VERSION)


def stop(context):
    try:
        ui = adsk.core.Application.get().userInterface
        cmd_def = ui.commandDefinitions.itemById(CMD_ID)
        if cmd_def:
            cmd_def.deleteMe()
    except Exception:
        pass
