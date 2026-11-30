# Satellite preprocessing quality report

**Generated:** 2026-11-30T10:24:16.385398+00:00
**Study area:** GHMC, Hyderabad, Telangana
**Output CRS:** EPSG:32644 (WGS 84 / UTM zone 44N)

Each acquisition is processed independently; dates are not composited.
Percentages use pixels whose centers fall inside GHMC as the denominator.
NoData, cloud, saturation, other-QA, and valid categories are disjoint.

## Runtime versions

- `numpy`: `2.2.6`
- `rasterio`: `1.4.3`
- `geopandas`: `1.1.1`
- `shapely`: `2.1.1`
- `pyproj`: `3.7.2`
- `matplotlib`: `3.10.3`

## Output quality

| Product | Source acquisition | Dimensions | Resolution (m) | Valid % | Cloud/shadow % | NoData % | Saturated % | Other QA % |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| Landsat surface temperature (C) | `LC08_L2SP_144048_20250414_20250424_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8870 | 0.1130 | 0.0000 | 0.0000 | 0.0000 |
| Landsat surface reflectance (bands 2-6) | `LC08_L2SP_144048_20250414_20250424_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8863 | 0.1130 | 0.0000 | 0.0007 | 0.0000 |
| Landsat surface temperature (C) | `LC08_L2SP_144048_20250430_20250508_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8314 | 0.1686 | 0.0000 | 0.0000 | 0.0000 |
| Landsat surface reflectance (bands 2-6) | `LC08_L2SP_144048_20250430_20250508_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8311 | 0.1686 | 0.0000 | 0.0003 | 0.0000 |
| Landsat surface temperature (C) | `LC09_L2SP_144048_20250422_20250423_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8572 | 0.1428 | 0.0000 | 0.0000 | 0.0000 |
| Landsat surface reflectance (bands 2-6) | `LC09_L2SP_144048_20250422_20250423_02_T1.tar` | 1350 × 995 | 30 × 30 | 99.8572 | 0.1428 | 0.0000 | 0.0000 | 0.0000 |
| Landsat surface temperature (C) | `LC09_L2SP_144048_20250508_20250513_02_T1.tar` | 1350 × 995 | 30 × 30 | 96.8908 | 3.1092 | 0.0000 | 0.0000 | 0.0000 |
| Landsat surface reflectance (bands 2-6) | `LC09_L2SP_144048_20250508_20250513_02_T1.tar` | 1350 × 995 | 30 × 30 | 96.8901 | 3.1092 | 0.0000 | 0.0007 | 0.0000 |
| Sentinel-2 NDVI | `S2B_MSIL2A_20250507T050659_N0511_R019_T44QKE_20250507T074549.SAFE.zip` | 2024 × 1492 | 20 × 20 | 96.7427 | 2.1347 | 0.0000 | 0.0000 | 1.1227 |
| Sentinel-2 NDBI | `S2B_MSIL2A_20250507T050659_N0511_R019_T44QKE_20250507T074549.SAFE.zip` | 2024 × 1492 | 20 × 20 | 97.2496 | 2.1347 | 0.0000 | 0.0000 | 0.6158 |
| Sentinel-2 NDWI | `S2B_MSIL2A_20250507T050659_N0511_R019_T44QKE_20250507T074549.SAFE.zip` | 2024 × 1492 | 20 × 20 | 97.1830 | 2.1347 | 0.0000 | 0.0000 | 0.6823 |

## Processing errors

None.

All output rasters are cropped to the GHMC bounding window and set to
NoData outside the boundary using pixel-center inclusion. Source
archives remain unchanged. Review source-specific valid percentages
before comparing dates or using a scene for downstream analysis.
