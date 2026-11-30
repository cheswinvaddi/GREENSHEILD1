# Satellite preprocessing

## Environment and commands

Use Python 3.12 and the pinned direct dependencies in `requirements.txt`.
Rasterio supplies the GDAL runtime used by the pipeline; a separate GDAL Python
binding is intentionally not installed because its ABI must match the system
GDAL library.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# Inspect the selected members and destinations without writing files.
.venv/bin/python scripts/preprocessing/extract_satellite_bands.py --dry-run

# Extract only the required native source assets.
.venv/bin/python scripts/preprocessing/extract_satellite_bands.py

# Inspect CRS, dimensions, resolution, NoData, data type, bounds, transform,
# and GHMC footprint overlap for every extracted raster.
.venv/bin/python scripts/preprocessing/validate_rasters.py

# Generate clipped LST, reflectance and index rasters plus the QC report.
.venv/bin/python scripts/preprocessing/run_preprocessing.py
```

Extraction is preflighted for every archive before writing. It writes selected
assets under `data/processed/{landsat,sentinel}/source_bands/`, keeps the source
filenames, and never modifies the original TAR or SAFE ZIP files. The Sentinel
selection is B02/B03/B04/B08 at 10 m and B11/SCL at 20 m; duplicated 20 m/60 m
optical assets and 60 m B11/SCL assets are not extracted. Same-size existing
extracted files are reused; a different-size collision fails unless
`--overwrite` is supplied. Every new file is copied through a temporary file
and renamed into place only after its size matches the archive member.

The raster validation report is `docs/RASTER_VALIDATION.md`. It verifies
metadata and footprint overlap, not pixel values. `rasterio` successfully
opened all extracted GeoTIFF and JPEG-2000 assets. Inputs are in EPSG:32644;
Landsat bands are 30 m, Sentinel optical bands are 10 m, and Sentinel B11/SCL
are 20 m. The three boundary files are topologically valid under Shapely and
the GHMC boundary is transformed from RFC 7946 WGS 84 into EPSG:32644 for
processing.

## Masking and scaling

### Landsat 8/9 Collection 2 Level-2

- Scale factors and offsets are read per scene from its MTL JSON Level-2
  parameters, not inferred from pixel presence.
- Surface temperature in Kelvin is
  `ST_B10 * TEMPERATURE_MULT_BAND_ST_B10 + TEMPERATURE_ADD_BAND_ST_B10`.
  The result is converted to Celsius by subtracting 273.15. The downloaded
  products report multiplier `0.00341802` and offset `149.0 K`, consistent with
  the [USGS Landsat Collection 2 Level-2 science products](https://www.usgs.gov/landsat-missions/landsat-collection-2-level-2-science-products).
- Landsat surface reflectance bands use each scene's MTL
  `REFLECTANCE_MULT_BAND_n` and `REFLECTANCE_ADD_BAND_n` values (the inspected
  products report `0.0000275` and `-0.2`).
- `QA_PIXEL` fill is NoData. Cloud/shadow masking includes dilated cloud,
  cirrus, cloud, cloud-shadow flags and medium/high cloud, shadow, or cirrus
  confidence. Snow flags/confidence are separately counted as other QA masks.
- `QA_RADSAT` bit 8 masks saturation in ST_B10. Bits 1-5 mask saturation in
  SR_B2-SR_B6. ST_QA and ST_CDIST NoData are respected; no arbitrary
  uncertainty or cloud-distance threshold is applied.

### Sentinel-2 Level-2A

- Reflectance uses the product metadata formula
  `(DN + BOA_ADD_OFFSET) / BOA_QUANTIFICATION_VALUE`, with the per-band mapping
  read from `MTD_MSIL2A.xml`. For this N0511 product the quantification value is
  10000 and the selected bands have `BOA_ADD_OFFSET = -1000`.
- DN zero is treated as NoData because the selected JP2 files advertise no
  NoData value in their raster headers; SCL class 0 is also NoData.
- SCL classes 2 and 3 are masked as cloud shadow, and classes 8, 9 and 10 as
  cloud/cirrus. For this product's Processing Baseline 05.11, Copernicus
  documents class 2 as cast shadow; class 7 is unclassified, not a cloud class,
  and is counted as other QA. Classes 1 (defective pixels) and 11 (snow/ice),
  and unknown classes, are also counted as other QA masks.

## Indices, grids, and clipping

Sentinel indices use the requested formulas:

- NDVI: `(B08 - B04) / (B08 + B04)`
- NDBI: `(B11 - B08) / (B11 + B08)`
- NDWI: `(B03 - B08) / (B03 + B08)`

All three indices are written on the native 20 m B11/SCL grid. To align the
10 m B02/B03/B04/B08 reflectance with the 20 m SWIR and SCL data without
upsampling categorical masks or B11, 10 m reflectance is aggregated with
GDAL/Rasterio `Resampling.average`. The source reflectance is not overwritten.
Index pixels with a non-positive/near-zero denominator or a result outside the
normalized-index domain `[-1, 1]` are masked as other QA; results are not
clipped. This prevents negative BOA-corrected reflectance near zero from
producing extreme, nonphysical index values.
No cross-date compositing is performed; each Landsat acquisition and the
Sentinel acquisition remain separate outputs.

Every thematic output is clipped to the GHMC polygon in EPSG:32644. The crop
uses the source raster grid and pixel-center inclusion; no reprojection of
satellite rasters is performed. Pixels outside the polygon, masked pixels, and
source NoData are written as `-9999` NoData, not filled or interpolated.
`data/processed/ghmc/clipped/manifest.json` indexes the clipped thematic
outputs without making duplicate raster copies.

## Quality report

`docs/PREPROCESSING_REPORT.md` records dimensions, resolution, valid,
cloud/shadow-masked, NoData, saturated, and other-QA percentages for every
output, plus processing errors and runtime package versions. Percentages use
the number of pixel centers inside GHMC as the denominator. The five pixel
categories are disjoint, so their percentages total 100% (subject to rounding).
Use these per-acquisition values to decide which scenes are suitable; the
pipeline does not treat the four Landsat dates as equally clear or comparable.

Existing derived outputs are not overwritten unless `--overwrite` is given.
The report should be reviewed before using the outputs for downstream analysis.

The class-2 interpretation follows the Copernicus
[Sentinel-2 processing documentation](https://sentiwiki.copernicus.eu/web/s2-processing),
which documents its PB 05.11 rename to CAST_SHADOW.
