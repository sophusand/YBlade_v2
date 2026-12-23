import math

from . import core


class FeatureOperations:
    NewBodyFeatureOperation = 'new body'
    JoinFeatureOperation = 'join'
    CutFeatureOperation = 'cut'


class ExtentDirections:
    PositiveExtentDirection = 0
    NegativeExtentDirection = 1


class DistanceExtentDefinition:
    @staticmethod
    def create(value):
        assert value.realValue > 0
        return value


class DesignTypes:
    ParametricDesignType = 'parametric'
    DirectDesignType = 'direct'


class Design:
    def __init__(self, design_type=DesignTypes.ParametricDesignType):
        self.designType = design_type
        self.timeline = Timeline()
        self.rootComponent = Component(self)
        self.activeComponent = self.rootComponent

    @staticmethod
    def cast(obj):
        return obj if isinstance(obj, Design) else None


class Timeline:
    def __init__(self):
        self.markerPosition = 0
        self.timelineGroups = TimelineGroups()

    def step(self):
        self.markerPosition += 1


class TimelineGroups(list):
    def add(self, start, end):
        assert end > start
        g = type('Group', (), {})()
        g.start, g.end, g.name = start, end, ''
        self.append(g)
        return g


def _dot(a, b):
    return sum(p * q for p, q in zip(a, b))


class Plane:
    """A plane through `origin` with sketch axes u and v and normal n."""

    def __init__(self, origin=(0, 0, 0), u=(1, 0, 0), v=(0, 1, 0), n=(0, 0, 1)):
        self.origin, self.u, self.v, self.n = origin, u, v, n
        self.name = ''
        self.isLightBulbOn = True
        self.geometry = type('G', (), {})()
        self.geometry.normal = core.Vector3D(*n)

    @property
    def z(self):
        return self.origin[2]

    def local(self, p):
        d = [a - b for a, b in zip(p, self.origin)]
        return _dot(d, self.u), _dot(d, self.v), _dot(d, self.n)

    def model(self, x, y, h=0.0):
        return tuple(o + x * a + y * b + h * c for o, a, b, c in zip(self.origin, self.u, self.v, self.n))


class PlaneInput:
    plane = None

    def setByOffset(self, base, value):
        assert abs(value.realValue) > 1e-12, 'zero offset plane'
        self.plane = Plane(base.model(0, 0, value.realValue), base.u, base.v, base.n)
        return True

    def setByAngle(self, axis, angle, base):
        assert axis == 'y axis'
        c, s = math.cos(angle.realValue), math.sin(angle.realValue)
        turn = lambda p: (p[0] * c + p[2] * s, p[1], p[2] * c - p[0] * s)
        self.plane = Plane(turn(base.origin), turn(base.u), turn(base.v), turn(base.n))
        return True


class ConstructionPlanes(list):
    def __init__(self, comp):
        super().__init__()
        self.comp = comp

    def createInput(self):
        return PlaneInput()

    def add(self, pin):
        p = pin.plane
        self.append(p)
        self.comp.design.timeline.step()
        return p


class SketchPoint:
    def __init__(self, p):
        self.geometry = p


class Spline:
    def __init__(self, pts):
        assert len(pts) >= 3
        for a, b in zip(pts, pts[1:]):
            assert math.dist((a.x, a.y, a.z), (b.x, b.y, b.z)) > 1e-9, 'coincident fit points'
        self.points = list(pts)
        self.startSketchPoint, self.endSketchPoint = SketchPoint(pts[0]), SketchPoint(pts[-1])
        self.isConstruction = False


class Line:
    def __init__(self, a, b):
        a, b = [p if isinstance(p, SketchPoint) else SketchPoint(p) for p in (a, b)]
        pa, pb = a.geometry, b.geometry
        assert math.dist((pa.x, pa.y, pa.z), (pb.x, pb.y, pb.z)) > 1e-7, 'zero-length line'
        self.start, self.end = self.startSketchPoint, self.endSketchPoint = a, b


class Circle:
    def __init__(self, centre, radius):
        assert radius > 0 and abs(centre.z) < 1e-9, 'circle centre off the sketch plane'
        self.centre, self.radius = centre, radius


class _CircleAdder:
    def __init__(self, store):
        self.store = store

    def addByCenterRadius(self, centre, radius):
        self.store.append(Circle(centre, radius))
        return self.store[-1]


class SketchCurves:
    def __init__(self, sketch):
        self.sketch = sketch
        self.sketchFittedSplines = _Adder(sketch.splines, Spline)
        self.sketchLines = _LineAdder(sketch.lines)
        self.sketchCircles = _CircleAdder(sketch.circles)


class _Adder:
    def __init__(self, store, kind):
        self.store, self.kind = store, kind

    def add(self, pts):
        item = self.kind(pts)
        self.store.append(item)
        return item


class _LineAdder:
    def __init__(self, store):
        self.store = store

    def addByTwoPoints(self, a, b):
        line = Line(a, b)
        self.store.append(line)
        return line


def _in_polygon(poly, x, y):
    hit = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            hit = not hit
    return hit


class Profile:
    def __init__(self, sketch, has=None):
        self.sketch, self.has = sketch, has


class Sketch:
    def __init__(self, comp, plane):
        self.comp, self.plane = comp, plane
        self.name = ''
        self.isLightBulbOn = True
        self.isComputeDeferred = False
        self.splines, self.lines, self.circles = [], [], []
        self.sketchCurves = SketchCurves(self)

    @property
    def profiles(self):
        """A spline closed by a line between its own end points, separate circles,
        and loops of lines that share their end points."""
        closed = [s for s in self.splines
                  if any(l.start is s.startSketchPoint and l.end is s.endSketchPoint for l in self.lines)]
        found = [Profile(self) for _ in closed]
        for c in self.circles:
            found.append(Profile(self, lambda x, y, c=c: math.hypot(x - c.centre.x, y - c.centre.y) < c.radius))
        lines = [] if closed else list(self.lines)
        if self.splines and not closed:         # a spline closed by a chain of lines
            s, chain = self.splines[0], [l for l in lines]
            assert chain[0].start is s.endSketchPoint and chain[-1].end is s.startSketchPoint
            assert all(a.end is b.start for a, b in zip(chain, chain[1:]))
            poly = [(p.x, p.y) for p in s.points] + [(l.end.geometry.x, l.end.geometry.y) for l in chain[:-1]]
            return core.ObjectCollection([Profile(self, lambda x, y: _in_polygon(poly, x, y))])
        while lines:
            loop = [lines.pop(0)]
            while loop[-1].end is not loop[0].start:
                following = [l for l in lines if l.start is loop[-1].end]
                if not following:
                    break
                lines.remove(following[0])
                loop.append(following[0])
            else:
                assert all(abs(l.start.geometry.z) < 1e-9 for l in loop), 'line off the sketch plane'
                poly = [(l.start.geometry.x, l.start.geometry.y) for l in loop]
                found.append(Profile(self, lambda x, y, poly=poly: _in_polygon(poly, x, y)))
        return core.ObjectCollection(found)

    def modelToSketchSpace(self, p):
        return core.Point3D(*self.plane.local((p.x, p.y, p.z)))

    def outline_3d(self):
        """The drawn outline in model space."""
        if not self.splines:
            c, turn = self.circles[0], [2 * math.pi * k / 90 for k in range(90)]
            return [self.plane.model(c.centre.x + c.radius * math.cos(a), c.centre.y + c.radius * math.sin(a))
                    for a in turn]
        s = self.splines[0]
        return [(p.x, p.y, p.z + self.plane.z) for p in s.points]


class Sketches(list):
    def __init__(self, comp):
        super().__init__()
        self.comp = comp

    def add(self, plane):
        s = Sketch(self.comp, plane)
        self.append(s)
        self.comp.design.timeline.step()
        return s


class Face:
    def __init__(self, body, plane, circle, lo, hi):
        self.body, self.plane, self.circle, self.lo, self.hi = body, plane, circle, lo, hi
        self.area = 2 * math.pi * circle.radius * (hi - lo)
        self.geometry = type('G', (), {'surfaceType': core.SurfaceTypes.CylinderSurfaceType})()


class Body:
    """`has(x, y, z)` tells whether a point is solid; `low` is the lowest z."""

    def __init__(self, sections, has=None, low=None):
        self.name = ''
        self.isValid = True
        self.sections = sections
        self.has = has or self._loft
        self.faces = core.ObjectCollection()
        self.physicalProperties = type('P', (), {})()
        self.boundingBox = type('B', (), {})()
        pts = [p for sec in sections for p in sec]
        if pts:
            n = len(pts)
            self.physicalProperties.centerOfMass = core.Point3D(*(sum(p[i] for p in pts) / n for i in range(3)))
            self.boundingBox.minPoint = core.Point3D(*(min(p[i] for p in pts) for i in range(3)))
        else:
            self.boundingBox.minPoint = core.Point3D(0, 0, low or 0)

    def _loft(self, x, y, z):
        for a, b in zip(self.sections, self.sections[1:]):
            za, zb = a[0][2], b[0][2]
            if za <= z <= zb:
                t = (z - za) / (zb - za)
                return _in_polygon([(p[0] + t * (q[0] - p[0]), p[1] + t * (q[1] - p[1]))
                                    for p, q in zip(a, b)], x, y)
        return False


class LoftInput:
    def __init__(self, op):
        self.operation = op
        self.loftSections = core.ObjectCollection()
        self.isSolid = False


class LoftFeatures:
    def __init__(self, comp):
        self.comp = comp
        self.made = []

    def createInput(self, op):
        return LoftInput(op)

    refuse_next = False

    def add(self, li):
        if self.made and self.refuse_next:
            LoftFeatures.refuse_next = False
            raise RuntimeError('ASM_LOFT')
        if len(li.loftSections) < 2:
            raise RuntimeError('loft needs two sections')
        feature = type('Loft', (), {})()
        feature.input = li
        feature.bodies = core.ObjectCollection([Body([p.sketch.outline_3d() for p in li.loftSections])])
        self.comp.bodies.append(feature.bodies[0])
        self.made.append(feature)
        self.comp.design.timeline.step()
        return feature


def _feature(comp, bodies):
    comp.design.timeline.step()
    f = type('Feature', (), {})()
    f.bodies = core.ObjectCollection(bodies)
    return f


class ExtrudeInput:
    def __init__(self, profiles, op):
        self.profiles, self.operation = profiles, op
        self.participantBodies = None

    def setOneSideExtent(self, extent, direction):
        d = extent.realValue
        self.range = (0.0, d) if direction == ExtentDirections.PositiveExtentDirection else (-d, 0.0)

    def setSymmetricExtent(self, distance, full):
        half = distance.realValue / (2.0 if full else 1.0)
        self.range = (-half, half)


class ExtrudeFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, profiles, op):
        return ExtrudeInput(profiles, op)

    def add(self, ein):
        lo, hi = ein.range
        plane, shapes = ein.profiles[0].sketch.plane, [p.has for p in ein.profiles]

        def tool(x, y, z):
            u, v, h = plane.local((x, y, z))
            return lo <= h <= hi and any(has(u, v) for has in shapes)

        if ein.operation == FeatureOperations.NewBodyFeatureOperation:
            body = Body([], tool, plane.z + (lo if plane.n[2] else 0.0))
            self.comp.bodies.append(body)
            body.faces = core.ObjectCollection(Face(body, plane, c, lo, hi) for c in ein.profiles[0].sketch.circles)
            return _feature(self.comp, [body])
        assert ein.operation == FeatureOperations.CutFeatureOperation
        assert ein.participantBodies, 'a cut must name its bodies'
        for body in ein.participantBodies:
            assert body in self.comp.bodies, 'the body is gone'
            body.has = lambda x, y, z, old=body.has: old(x, y, z) and not tool(x, y, z)
        return _feature(self.comp, ein.participantBodies)


class CombineFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, target, tools):
        ci = type('CombineInput', (), {})()
        ci.target, ci.tools, ci.operation, ci.isKeepToolBodies = target, tools, None, False
        return ci

    def add(self, ci):
        for t in ci.tools:
            assert t in self.comp.bodies and t is not ci.target
            if not ci.isKeepToolBodies:
                self.comp.bodies.remove(t)
                t.isValid = False
        if ci.operation == FeatureOperations.CutFeatureOperation:
            old, tools = ci.target.has, [t.has for t in ci.tools]
            ci.target.has = lambda x, y, z: old(x, y, z) and not any(has(x, y, z) for has in tools)
            return _feature(self.comp, [ci.target])
        assert ci.operation == FeatureOperations.JoinFeatureOperation
        every = [ci.target.has] + [t.has for t in ci.tools]
        ci.target.has = lambda x, y, z: any(has(x, y, z) for has in every)
        ci.target.boundingBox.minPoint.z = min(b.boundingBox.minPoint.z for b in [ci.target, *ci.tools])
        return _feature(self.comp, [ci.target])


class SplitBodyFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, body, plane, extended):
        return body, plane

    def add(self, si):
        body, plane = si
        assert plane.n == (0, 0, 1)
        z0, old = plane.z, body.has
        upper = Body([], lambda x, y, z: z > z0 and old(x, y, z), z0)
        body.has = lambda x, y, z: z < z0 and old(x, y, z)
        self.comp.bodies.append(upper)
        return _feature(self.comp, [upper, body])          # the order is not promised


class CircularPatternFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, bodies, axis):
        assert axis == 'y axis'
        pi = type('PatternInput', (), {})()
        pi.bodies = bodies
        return pi

    def add(self, pi):
        n, made = int(pi.quantity.realValue), []
        for k in range(1, n):
            a = pi.totalAngle.realValue * k / n
            c, s = math.cos(a), math.sin(a)
            for b in pi.bodies:
                made.append(Body([], lambda x, y, z, has=b.has, c=c, s=s: has(x * c - z * s, y, x * s + z * c)))
        self.comp.bodies.extend(made)
        return _feature(self.comp, made)


class ThreadFeatures:
    """Right-handed M40x3 on a cylinder round the Y axis."""

    def __init__(self, comp):
        self.comp = comp

    def createThreadInfo(self, internal, kind, designation, grade):
        assert (internal, kind, designation, grade) == (False, 'ISO Metric profile', 'M40x3', '6g')
        return 0.3

    def createInput(self, faces, pitch):
        ti = type('ThreadInput', (), {})()
        ti.faces, ti.pitch, ti.isModeled, ti.isFullLength = faces, pitch, False, False
        return ti

    def add(self, ti):
        assert ti.isModeled and ti.isFullLength
        face, = ti.faces
        assert abs(face.circle.radius - 2.0) < 1e-9, 'the cylinder does not match the thread'
        y0 = face.plane.origin[1] + (face.lo if face.lo == 0 else face.hi) * face.plane.n[1]

        def crest(x, y, z):     # major 19.88, pitch radius 19.0, minor 18.16 mm, as measured in Fusion
            r = math.hypot(x, z)
            # forwards is -y; the ridge advances with the angle from x to z
            turn = ((y0 - y) / ti.pitch - math.atan2(z, x) / (2 * math.pi)) % 1.0
            off = abs(turn - 0.5) * ti.pitch
            return r < 1.816 or r < 1.988 and off < 0.072 + (1.9 - r) * math.tan(math.radians(30))
        old = face.body.has
        face.body.has = lambda x, y, z: old(x, y, z) and crest(x, y, z)
        return _feature(self.comp, [face.body])


class ScaleFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, bodies, point, factor):
        assert point == 'origin'
        si = type('ScaleInput', (), {})()
        si.bodies = bodies
        si.setToNonUniform = lambda *k: setattr(si, 'k', [v.realValue for v in k])
        return si

    def add(self, si):
        a, b, c = si.k
        for body in si.bodies:
            body.has = lambda x, y, z, old=body.has: old(x / a, y / b, z / c)
        return _feature(self.comp, si.bodies)


class RevolveFeatures:
    def __init__(self, comp):
        self.comp = comp

    def createInput(self, profile, axis, op):
        assert axis == 'y axis' and op == FeatureOperations.NewBodyFeatureOperation
        ri = type('RevolveInput', (), {})()
        ri.profile = profile
        ri.setAngleExtent = lambda symmetric, angle: setattr(ri, 'angle', angle.realValue)
        return ri

    def add(self, ri):
        assert abs(ri.angle - 2 * math.pi) < 1e-9 and ri.profile.sketch.plane.n == (0, 0, 1)
        body = Body([], lambda x, y, z: ri.profile.has(math.hypot(x, z), y))
        self.comp.bodies.append(body)
        return _feature(self.comp, [body])


class MoveInput:
    def __init__(self, bodies):
        self.bodies, self.transform = bodies, None

    def defineAsFreeMove(self, transform):
        self.transform = transform
        return True


class MoveFeatures:
    def __init__(self, comp):
        self.comp = comp
        self.made = []

    def createInput2(self, bodies):
        return MoveInput(bodies)

    def add(self, mi):
        assert mi.transform is not None
        self.made.append(mi)
        self.comp.design.timeline.step()
        return mi


class Features:
    def __init__(self, comp):
        self.loftFeatures = LoftFeatures(comp)
        self.moveFeatures = MoveFeatures(comp)
        self.extrudeFeatures = ExtrudeFeatures(comp)
        self.combineFeatures = CombineFeatures(comp)
        self.splitBodyFeatures = SplitBodyFeatures(comp)
        self.circularPatternFeatures = CircularPatternFeatures(comp)
        self.threadFeatures = ThreadFeatures(comp)
        self.scaleFeatures = ScaleFeatures(comp)
        self.revolveFeatures = RevolveFeatures(comp)


class Component:
    def __init__(self, design):
        self.design = design
        self.xYConstructionPlane = Plane()
        # as in Fusion: the sketch's y axis on the XZ plane runs along -Z
        self.xZConstructionPlane = Plane(u=(1, 0, 0), v=(0, 0, -1), n=(0, 1, 0))
        self.yConstructionAxis = 'y axis'
        self.originConstructionPoint = 'origin'
        self.constructionPlanes = ConstructionPlanes(self)
        self.sketches = Sketches(self)
        self.features = Features(self)
        self.bodies = []
