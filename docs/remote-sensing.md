# Remote sensing of fields (Phase 7d)

Status: **implemented**, tested on **real** Sentinel-2 data (a bundled sample) and on synthetic scenes with known
answers.

The Remote sensing tab (Advanced modules page) turns Sentinel-2 satellite images into per-field information: how
green each field is on each date, how that develops through the season against the crop's stages, and which parts
of a field are consistently weaker (management zones), with a check on whether those zones are worth acting on.

## Getting images

Three ways, all on the Remote sensing tab:

1. **Load the sample**: seven real Sentinel-2 dates (November 2023 to April 2024) over farmland near Sangrur,
   Punjab, with five sample blocks. One click; no internet needed. See "The sample" below.
2. **Find images** for a farm: searches the free Sentinel-2 Level-2A archive on Earth Search (Element 84, AWS Open
   Data) for the farm's area and dates. Choose up to 8 dates; only the area around the farm is downloaded (about
   200 kB per date with six bands), not the 1 GB tile. Needs internet. The area is the farm's fields plus 100 m, or
   1 km around the farm's location if no fields are drawn.
3. **Upload** a scene:
   - a ZIP of band files with the band in each file name (`B02`, `B03`, `B04`, `B08`, `B11`, `SCL`...), such as an
     export from Copernicus Browser;
   - a SAFE product ZIP from the Copernicus Data Space (the 10 m bands are taken from `R10m`, others from the finest
     resolution present; the date and offset come from `MTD_MSIL2A.xml`);
   - one multi-band GeoTIFF, with the band order given at upload if the bands have no names.

Each scene records its origin (real, synthetic or derived), its source and licence, and its SHA-256.

**Licence.** Sentinel-2 data are free and open under the Copernicus licence. Outputs carry the line
"Contains modified Copernicus Sentinel data [year]"; the results page shows it.

## What the analysis does

For every chosen scene, sorted by date:

1. **Reads the fields' area** (fields plus 100 m) on the scene's own 10 m grid. 20 m bands (B11, SCL) are resampled
   to 10 m (nearest neighbour for SCL). Areas over 2 million pixels are read coarser, and the page says so.
2. **Converts to surface reflectance**: `(DN + offset) / 10000`, the ESA Level-2A formula. Since processing baseline
   04.00 (25 January 2022) ESA products add 1000 to the digital numbers (offset −1000). The offset comes from the
   scene's metadata (SAFE `BOA_ADD_OFFSET`, the downloader's `scene.json`, or GeoTIFF scale/offset tags). Without
   metadata, "auto" looks at the darkest 0.5% of red pixels: values of 1000 or more mean the offset is there. A
   metadata offset that would make those pixels clearly negative (physically impossible) is overruled, with a note.
   The offset can also be set by hand.
3. **Computes indices**: NDVI (Rouse et al. 1974), EVI (Huete et al. 2002), SAVI (Huete 1988), GNDVI (Gitelson et
   al. 1996), NDMI (Gao 1996) and NDWI (McFeeters 1996). An index whose bands are missing is skipped for that scene.
4. **Leaves out clouds** using the Level-2A scene classification layer (SCL): no data, saturated, cloud shadow,
   medium and high probability cloud, thin cirrus, and snow. Optionally the cloud mask is grown by a distance.
   Without an SCL band the page warns that clouds are included.
5. **Per field**: pixels whose centre is inside the boundary; count, usable share, area, mean, median, standard
   deviation, 10th and 90th percentiles, and the share of the field in four broad NDVI bands. The FAO-56 crop
   stage on that date comes from the field's sowing date and its crop's stage lengths (or the field's own).

Then, per field:

- **Time series** of the median of each index. A date counts as "clear" for a field when at least 80% of its
  pixels are usable; other dates are drawn hollow. Dates more than 60 days apart start a new season (lines break).
- **Season check**: the date of the NDVI peak within the season, and its FAO-56 stage. It is descriptive: it shows
  whether the stage lengths fit what the canopy did.
- **Management zones**: k-means on the zone index (NDVI by default, seeded) within the field, on the clear date with
  the field's highest median in the latest season (peak canopy). For each zone: mean, range, area and share; for
  the field: the share of variance the zones explain and their spatial coherence (share of neighbouring pixel
  pairs in the same zone).
- **Zone stability**: zones are drawn the same way on every other clear date of the same season with the crop up
  (median at least 70% of the field's peak). Their agreement with the chosen zones is measured with the adjusted
  Rand index (1 = the same zones, 0 = chance), together with the Pearson correlation of pixel values. As a rough
  reading guide, 0.6 or more is stable and under 0.3 unstable. When the analysis includes other seasons, agreement
  with their canopy dates is reported separately: it shows whether the pattern persists from year to year.

Results include maps of the true colour and of the first index for up to 6 dates (evenly spread), drawn at the
native 10 m resolution with field outlines on top, plus zone maps cropped to their fields.

## The sample

Location: farmland near Sangrur, Punjab, India (about 30.30° N, 75.95° E), an area of about 1.9 × 1.9 km on
Sentinel-2 tile 43REP. Dates: 15 Nov 2023, 18 Dec 2023, 27 Jan 2024, 16 Feb 2024, 2 Mar 2024 (partly cloudy),
14 Mar 2024 and 8 Apr 2024. All are Level-2A, processing baseline 05.09–05.10, from Earth Search.

**The five blocks are rectangles drawn for demonstration, not surveyed field boundaries.** Each spans several real
parcels (Punjab parcels are small), so differences within a block are partly differences between parcels. Crop and
sowing date are assumed (wheat, 10 November 2023, a typical rabi sowing time), not observed. Files:
`docs/data/samples/sentinel2-punjab/` (`blocks.json` and seven scene ZIPs, 1.6 MB).

### Results (zones: 3, seed 1)

Median NDVI per block:

| Block | 15 Nov | 18 Dec | 27 Jan | 16 Feb | 2 Mar | 14 Mar | 8 Apr |
|---|---|---|---|---|---|---|---|
| A (dense wheat), 4.40 ha | 0.21 | 0.46 | 0.85 | 0.88 | 0.83 | 0.86 | 0.35 |
| B (bare parcels and wheat), 13.13 ha | 0.18 | 0.31 | 0.65 | 0.66 | (0.67) | 0.55 | 0.24 |
| C (east), 9.39 ha | 0.19 | 0.48 | 0.89 | 0.89 | (cloud) | 0.89 | 0.43 |
| D (road and bare parcel), 8.36 ha | 0.15 | 0.64 | 0.84 | 0.84 | (0.80) | 0.85 | 0.41 |
| E (centre), 9.68 ha | 0.17 | 0.45 | 0.85 | 0.87 | (0.76) | 0.87 | 0.40 |

Values in brackets: less than 80% of the block was clear. The series shows the rabi wheat cycle: bare soil at
sowing, green-up through December and January, a plateau from late January to mid-March, and senescence by April.

Findings:

1. **Offsets.** Earth Search items say `earthsearch:boa_offset_applied: true`, and their pixel values already have the
   offset removed. Their STAC metadata still lists `offset: -0.1`, and applying it would make the darkest red pixels
   −0.079 reflectance and NDVI exceed 1. The downloader therefore records offset 0 for such items, and the reader's
   dark-pixel check would catch the opposite mistake. A test covers all three cases.
2. **Clouds.** On 2 March, 47% of the blocks' area was masked as cloud. The remaining pixels still read lower than
   the clear dates either side (median NDVI difference −0.032 against the mean of 16 Feb and 14 Mar). Growing the
   mask by 50 m reduced this only to −0.025 while losing a quarter of the remaining pixels: the haze is widespread,
   not only at cloud edges. EVI was inflated on that date (area median 0.83 against 0.65–0.69 on clear dates),
   because haze raises the blue band in EVI's denominator. Partly cloudy dates are best treated as unreliable,
   which is why the series marks them.
3. **Crop stages.** With the default FAO-56 wheat stage lengths in the platform (20/25/50/30 days, 125 days in
   all) and the assumed sowing date, every block peaks in the "late season" (day 98; mid-season ends on day 95).
   The canopy stayed at its plateau until 14 March and had fallen by 8 April, about four weeks longer than the
   defaults allow. Either the stage lengths are too short for Punjab wheat, or sowing was later than assumed; the
   stage lengths are editable per field.
4. **Zones and their stability.** The zones explain 84–97% of the within-block variance on the peak date, but they
   are only consistent across dates where the contrast is real:

   | Block | Zone agreement across canopy dates | Pearson r | Reading |
   |---|---|---|---|
   | A | 0.33 (3 dates) | 0.89 | partly stable |
   | B | 0.77 (2) | 0.95 | stable: bare parcels next to wheat |
   | C | 0.69 (2) | 0.83 | stable |
   | D | 0.41 (3) | 0.68 | partly stable |
   | E | 0.23 (2) | 0.73 | unstable: uniform dense wheat |

   Where the whole block is dense wheat (A, E), the zones mostly split small differences that change from date to
   date. Zone maps are useful where the agreement is high, and misleading where it is low, which is why the page
   shows it next to every zone map.
5. **From year to year.** Adding 5 February 2025 (found and downloaded with "Find images") gives agreement of only
   0.12–0.33 between the 2025 zones and the 2023–24 canopy dates. Parcels within the blocks changed between years,
   so one season's zones should not be carried into the next without checking.

Run it: Remote sensing tab → "Load the sample" → "Analyse 7 images". Or on the command line (about 1 second):

```powershell
uv run smartagri plugins run analysis:remote_sensing --params docs\data\remote-sensing-demo.json --out results\rs
```

## Tests

`packages/core/tests/test_remote_sensing.py` builds synthetic scenes with known NDVI, a stressed corner and a cloud,
and checks:

- statistics against the truth;
- cloud masking: statistics come from the clear pixels only;
- that the zones recover the stressed corner exactly (adjusted Rand index 1);
- offsets from metadata and from the data, and overruling an impossible offset;
- SAFE and multi-band GeoTIFF layouts;
- errors;
- determinism (same seed, identical result);
- crop stages and Earth Search's offset flag.

It also runs the real sample. `apps/api/tests/test_remote_sensing_api.py` covers loading the sample, the preview,
a job whose file paths are always filled in by the server, editing, deleting and upload errors.

## Limits

- Sentinel-2 pixels are 10 m (20 m for B11 and SCL). Fields under about 0.5 ha have few pixels, and boundary pixels
  mix the field with roads, bunds and neighbours.
- Sen2Cor's classification misses some thin cloud and haze (finding 2), so dates marked partly cloudy are
  unreliable even after masking.
- Indices describe canopy greenness and water content, not yield or nutrient status. Differences need checking in
  the field before any action.
- The NDVI bands in the cover bar are broad and crop-agnostic, not agronomic thresholds.
- Earth Search search and download need internet. Search uses the whole tile's cloud cover; cloud over the farm is
  measured after download.
- SAFE reading is tested with a synthetic archive of the same layout, not yet with a downloaded product.
- The sample blocks are drawn rectangles, and the crop and sowing date are assumed.
