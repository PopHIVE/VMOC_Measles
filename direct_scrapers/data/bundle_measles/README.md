# `bundle_measles` — Combined Direct Jurisdiction Measles Bundle

`dcf` data bundle project (`type = "bundle"`) combining all **48** direct state/city measles scrapers (`108` standardized `.csv.gz` files across `data_state.csv.gz`, `data_age.csv.gz`, and `data_county.csv.gz`) into a single unified tall-format Parquet distribution file:

- `dist/measles_direct.parquet`
- `dist/datapackage.json`

## Schema (`dist/measles_direct.parquet`)

| Column | Type | Description |
| :--- | :--- | :--- |
| `geography` | `character` | 2-digit state FIPS, 5-digit county FIPS, or `3651000` (New York City) |
| `geography_name` | `character` | State, county, or city name from `resources/all_fips.csv.gz` |
| `state` | `character` | Two-letter postal state code (`AK`..`WY`, `NY` for NY & NYC) |
| `geography_level` | `character` | `state`, `county`, or `city` |
| `dataset` | `character` | `state` (`data_state.csv.gz`), `age` (`data_age.csv.gz`), or `county` (`data_county.csv.gz`) |
| `time` | `character` | Observation / report date (`YYYY-MM-DD`) |
| `age` | `character` | Reported age bracket for `dataset == "age"`, or `"Total"` for overall state/county rows |
| `value` | `double` | Reported measles case count (`NA` when suppressed or informational-only) |
| `source_update_date` | `character` | Upstream source data update date (`YYYY-MM-DD`) |
| `source` | `character` | Direct scraper folder ID (`ak`..`wy`, `nyc`) |

## Rebuild & Check

```r
# Rebuild bundle from direct_scrapers/ project root (or pass project_dir = "direct_scrapers")
dcf::dcf_process("bundle_measles", project_dir = "direct_scrapers", clear_state = TRUE)

# Validate bundle dist/ outputs and measure_info.json
dcf::dcf_check("bundle_measles", project_dir = "direct_scrapers")
```
