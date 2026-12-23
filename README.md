# YBlade v5 - import wind turbine blades into Fusion 360

A Fusion 360 script that builds the wind turbine rotor you designed in
[Wind Turbine Designer](https://github.com/sophusand/windturbine_calculator): the blade, split for the printer if you like, and the hub it fits.
Every choice is made there and saved in its `.json` export. Here you only press *Import*.

![Blade Import Demo](Blade%20importing.gif)

## What's new in v5

- **One button and a summary.** The settings are gone from Fusion. The newest export from
  Wind Turbine Designer is already chosen when the dialog opens.
- **The file decides.** Number of blades, hub, split, pins, shaft hole and whole rotor
  are read from the file.
- **One hub.** Wind Turbine Designer draws the bodies Fusion made, and writes the hub's measures in
  the file. A file made for another hub is refused.
- **No metal screws.** The option from v4 is gone; the printed dome holds the hub together.

A `.json` without choices, and a QBlade `.bld` with its `.afl`, still give the blade alone.
Need the old settings? YBlade v4 can stay installed next to v5; it is the commit before v5 in this
repository's history.

An export for 5 blades was built in Fusion in December 2026, from file to rotor: 13 solid bodies,
no failed steps and no overlaps. The dialog itself has only been tested outside Fusion, and
nothing has been printed yet, so print a foot, a hub and a dome first and try the fit.

### One hub for every blade

- The hub is 100 mm across, and the blade begins **60 mm** from the rotor centre.
  Wind Turbine Designer does this for you.
- Print one hub for each number of blades, 2 to 5. More do not fit round it.
- The back has a shaft hole, four 5.9 mm holes on a 24 mm circle and a recess of
  32.4 mm for the generator's flange, as on the club's own hub.
- The dome has the same M40x3 thread as the club's own. It fits a hub for any number
  of blades, so print it once.
- There is a 1.5 mm gap between the halves, and the feet have 0.6 mm of play. The feet
  are therefore squeezed first, and about 0.9 mm of air is left between the halves: the
  whole force of the thread goes to the feet.
- The measures are constants at the top of `YBlade.py`. Changing them means that
  old blades and new hubs no longer fit each other. Wind Turbine Designer needs the same
  measures (`core/parts.py`) and new drawings (`tools/hub_mesh.py`).

### Putting it together

1. Print one hub, and as many root and tip parts as there are blades. Print the
   blade parts standing on the cut, never lying down: the plate of the foot carries the
   whole pull of the blade and is only strong along the layers. Print the foot with
   100 % infill.
2. Glue the pins and the whole cut face with epoxy. The pins only line the parts
   up: **the glue carries the blade.**
3. Lay the feet in the back half, put the front half on, and screw the dome on tight.
   There must still be a gap between the halves all the way round. If they touch, the
   feet are not held: stop and find out why. Check that the dome is tight before each run.
4. Weigh the blades, and balance the rotor before it runs.

A blade that comes loose is dangerous. Test the joints by pulling, start in weak
wind, and stay out of the plane of the rotor and away from in front of and behind it.
Wind Turbine Designer makes a rough check of the foot. Nothing covers the hub or the
glued joint.

## What's new in v3

v3 is mostly fixes. If v2 gave you a bumpy leading edge, a failed loft or a
blade with the wrong thickness, this is why:

- **Real loft instead of a sweep.** v2 swept the first section along a guide
  rail, which only approximates the chord and twist between stations and left
  a wavy leading edge. v3 draws every station and lofts through all of them.
- **Sharp trailing edges work.** QBlade airfoil files start and end on the same
  point, so the line that closes the outline has zero length, and a loft
  through such outlines fails (`ASM_BAD_UV_SKIN_DIR` and similar). v3 opens the trailing edge to a
  minimum thickness you choose (0.5 mm by default), which is also what a
  3D printer can actually make.
- **Stations are no longer thrown away.** v2 skipped a station if its chord
  changed less than 1 cm and its twist less than 1°, which on a small blade
  removed most of them. v3 leaves a station out only if the blade would move
  less than a set tolerance (0.05 mm by default) without it.
- **Section shape can change along the blade.** In the combined `.json` format
  every station may carry its own outline, e.g. thick at the root and thin at
  the tip.
- **Your own sketches stay visible.** v2 hid every sketch in the component.
- **Running it twice is safe.** v2 never ended, so running it again in the same
  Fusion session could attach its handlers twice and reuse a stale airfoil file.
- **A clearer dialog.** File names instead of long paths, short labels with
  explanations in the tooltips, and a preview of what will be built - number
  of stations, blade length, skipped circular root sections - before you press
  Import.
- **Repeated points, reversed outlines and Lednicer-format airfoil files** are
  handled.
- **No toolbar button.** A script ends when its dialog closes, so a button it
  leaves behind stops working. Run YBlade from Scripts and Add-Ins.

The way sections are placed is unchanged from v2: a QBlade blade that imported
fine before comes out in the same place, to within a fraction of a millimetre.

## Installation

1. Download this repository (Code -> Download ZIP) and unzip it, or clone it.
2. In Fusion 360: **Utilities -> Add-Ins -> Scripts and Add-Ins**.
3. Next to "My Scripts" press **+** and choose the downloaded folder.
4. **YBlade** appears in the list.

You can also copy the folder into Fusion's script folder:

- **Windows:** `%appdata%\Autodesk\Autodesk Fusion 360\API\Scripts`
- **macOS:** `~/Library/Application Support/Autodesk/Autodesk Fusion 360/API/Scripts`

v5 uses its own command name, so it can sit next to an older YBlade.

## Usage

1. In Wind Turbine Designer: make your choices, and press **Export to Fusion**.
2. In Fusion: open or create a design, and run **YBlade** from Scripts and Add-Ins.
3. Check the summary, and press **Import**. *Choose another file...* picks an older export.

### Result and orientation

You get one solid body, named after the file, plus one sketch and construction
plane per station (hidden) - all in one timeline group.

- The blade runs along **+Z**, root to tip.
- The sections lie in XY planes, stacked on the pitch axis.
- The rotor axis is parallel to **Y**; the wind comes from the **-Y** side.
  The flatter (pressure) side of the blade faces the wind.

With a hub or a whole rotor the blade keeps its real distance from the centre. Otherwise its
root is at Z = 0.

## The combined .json format

One file holds the stations and the section outline. Fysik Klubben's
Wind Turbine Designer exports it, and it is easy to write from a spreadsheet or a
script.

```json
{
  "meta":    { "name": "My blade", "units": "Meter" },
  "airfoil": { "name": "NACA 4812", "coordinates": [[1.0, 0.0], [0.98, 0.01], "..."] },
  "blade": [
    { "pos": 0.0916, "chord": 0.0733, "twist": 19.15, "p_axis": 0.296 },
    { "pos": 0.1074, "chord": 0.0678, "twist": 16.26, "p_axis": 0.296 },
    { "pos": 0.36,   "chord": 0.0257, "twist": 1.24,  "p_axis": 0.296,
      "points": [[1.0, 0.0], "..."] }
  ]
}
```

| Field | Meaning |
|---|---|
| `meta.num_blades` | Number of blades. Needed for the hub and the rotor. |
| `meta.units` | `Meter`, `Decimeter`, `Centimeter` or `Millimeter` (default `Meter`). Applies to `pos` and `chord`. |
| `build` | Optional: `version` 1, `hub`, `split` and `rotor` (true or false), `cut_at` (from the root, 0 is the middle), `pin`, `pin_depth` and `shaft` (in `meta.units`). |
| `hub` | The hub's measures in mm. Needed when `build.hub` is true, and must match `hub_measures()`. |
| `airfoil.coordinates` | The section outline for chord 1, Selig order: trailing edge -> top -> nose -> bottom -> trailing edge. |
| `blade[].pos` | Distance from the rotor centre. |
| `blade[].chord` | Chord length. |
| `blade[].twist` | Twist in degrees. |
| `blade[].p_axis` | Pitch axis as a fraction of the chord from the nose (default 0.25). |
| `blade[].points` | Optional: this station's own outline, same format as `airfoil.coordinates`. Use the same number of points at every station so the loft can match them up. |

`airfoil` may be left out if every station has `points`. `offset_x` and
`offset_y` are read but ignored - see Known limitations.

An example is in `bladeExample/Combined json/`.

## Troubleshooting

**"Fusion could not loft through the stations".** Try a thicker trailing edge
(`TE_GAP` in `YBlade.py`). Very thin, very
twisted sections near the tip are the usual cause.

**"gave 0 closed regions" / "fewer than five distinct points".** The airfoil
file is not a single outline. Open it in a text editor: it should be one list of
x y pairs, or Lednicer format with the point counts on the second line.

**The blade starts later than in QBlade.** Circular root sections are left out
on purpose - model the root fitting yourself. The summary says how many were
skipped.

**The blade looks thicker or thinner than expected.** In QBlade files every
station uses the airfoil file you chose. If your blade uses several airfoils,
use the combined `.json` format with `points` per station.

## Known limitations

- **One airfoil for QBlade files.** QBlade blade files name polar files, not
  airfoil files, so YBlade cannot look the airfoils up. Every station gets the
  shape from the `.afl` you choose.
- **Offsets are ignored.** QBlade's OFFSET_X / OFFSET_Y (sweep and prebend) are
  not applied; every section is stacked on its pitch axis. The summary warns
  when a file has offsets.
- **Circular root sections are skipped**, see above.

## For developers

The file reading and the geometry do not use the Fusion API and are tested
without Fusion, against a small stand-in for the API in `tests/fake_adsk`:

```bash
python3 -m unittest discover -s tests -v
```

The tests also check that v3 places the sections where v2 did, and that no
left-out station lies further than the tolerance from the blade.

## Changelog

- **5.0.0 (2026-12)** - All choices come from the file; one-button dialog; the hub is checked
  against the file; no metal screws.
- **4.0.0 (2026-12)** - Optional split with pin holes, foot and hub, and whole
  rotor.
- **3.0.0 (2026-11)** - Loft through all stations instead of a guided sweep;
  trailing edge opened to a minimum thickness; tolerance-based station thinning;
  per-station outlines in the `.json` format; preview in the dialog; only the
  script's own sketches are hidden; the script ends cleanly; works in direct
  modelling designs; tests.
- **2.x (2025-12)** - Solid-only workflow, status log, toolbar button,
  hub-offset removal, centre-of-mass positioning, QBlade CE 2.x files.
- **1.x (2019-2021)** - Original script by Jan Mrázek.

## Credits

Original script by Jan Mrázek ([yaqwsx](https://github.com/yaqwsx)), 2019-2021.
QBlade CE 2.x support, v2 to v5 by sophusand and
[Fysik Klubben](https://www.instagram.com/fysik_klubben/).

MIT licence - see `LICENSE`.
