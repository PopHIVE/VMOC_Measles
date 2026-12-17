# =============================================================================
# Combined county case table: VMoC briefs + direct jurisdiction scrapers
#
# Writes data/tables/us_county_cases_combined.csv, which holds:
#   * every US row of data/tables/subnational_county_department_cases_by_report.csv,
#     unchanged (source = "vmoc_brief"), and
#   * one row per county per upstream update date from the direct scrapers
#     (source = "direct_scraper").
#
# Which scraper county files are used comes from direct_scrapers/vmoc_mapping.csv
# (dataset = "county"):
#   * append = "yes": calendar-year confirmed counts, written to cases_YYYY
#     (only years that already have a cases_YYYY column in the VMoC table);
#   * append = "mapped" with vmoc_column = "cases_cumulative" (Idaho, Utah):
#     counts since the 2025 outbreaks began, written to cases_cumulative;
#   * everything else (rolling windows, single outbreaks, confirmed + probable,
#     stale snapshots) is left out.
# Suppressed county values (NA, e.g. Kansas "1-5") are dropped. On scraper rows
# cases_cumulative is not derived from the yearly columns: it is filled only
# for the cumulative sources above. The other VMoC columns stay blank.
#
# Seven columns are added at the end of the VMoC layout:
#   case_definition what the row's counts are: "Confirmed" (almost every row),
#                   "Confirmed + probable" or "Confirmed, 2025-26 combined".
#                   Filter on it before comparing or adding up rows.
#   case_definition_note  why a row is not plain "Confirmed" (blank otherwise)
#   county_fips     5-digit county FIPS (VMoC rows: matched on state + county
#                   name; blank when the name does not match)
#   source          vmoc_brief | direct_scraper
#   as_of_date      ISO date the counts are as of (VMoC data_as_of parsed,
#                   falling back to report_date; scraper source_update_date,
#                   else the snapshot time)
#   retrieved_date  scraper rows: first date the scraper saw the snapshot
#   source_url      upstream page for scraper rows
#
# The VMoC table is never modified. Run from the repository root:
#   Rscript direct_scrapers/scripts/build_combined_county_table.R
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr)
  library(tidyr)
})

vmoc_path    <- "data/tables/subnational_county_department_cases_by_report.csv"
mapping_path <- "direct_scrapers/vmoc_mapping.csv"
fips_path    <- "direct_scrapers/resources/all_fips.csv.gz"
scraper_dir  <- "direct_scrapers/data"
out_path     <- "data/tables/us_county_cases_combined.csv"

stopifnot(file.exists(vmoc_path), file.exists(mapping_path), file.exists(fips_path),
          dir.exists(scraper_dir))

parse_as_of <- function(x) {
  d <- suppressWarnings(lubridate::parse_date_time(
    x, orders = c("Ymd", "mdY", "BdY", "dBY", "dbY", "bdY"), quiet = TRUE
  ))
  as.Date(d)
}

# --- County names / FIPS -----------------------------------------------------
fips <- vroom::vroom(fips_path, col_types = vroom::cols(.default = "c"),
                     show_col_types = FALSE) %>%
  filter(nchar(geography) == 5)

state_lk <- tibble(state = c(state.abb, "DC"), admin1 = c(state.name, "District of Columbia"))

# "Cache County" -> admin2 "Cache", admin2_type "County" (the VMoC convention)
TYPE_RE <- "\\s+(County|Parish|Borough|Census Area|Municipality|City and Borough|city)$"
county_names <- fips %>%
  mutate(admin2_type = ifelse(grepl(TYPE_RE, geography_name),
                              trimws(sub(paste0("^.*?", TYPE_RE), "\\1", geography_name, perl = TRUE)),
                              "County"),
         admin2 = trimws(sub(TYPE_RE, "", geography_name))) %>%
  transmute(county_fips = geography, state, admin2,
            admin2_type = ifelse(admin2_type == "city", "City", admin2_type)) %>%
  left_join(state_lk, by = "state")

# Name matching for VMoC rows (same rules as data/comparison/DIRECT_SCRAPER_QC.Rmd)
norm <- function(x) {
  x <- tolower(trimws(x))
  x <- sub("\\s+(county|parish|borough|census area|municipality|city and borough|city)$", "", x)
  x <- sub("^st\\.?\\s+", "saint ", x)
  gsub("[^a-z0-9]", "", x)
}
VMOC_NAME_FIX <- c("Miani-Dade" = "Miami-Dade", "Andrew" = "Andrews")  # slide typos
fips_lk <- fips %>%
  mutate(key = norm(geography_name), is_city = grepl(" city$", geography_name)) %>%
  arrange(is_city) %>%
  distinct(state, key, .keep_all = TRUE) %>%
  select(state, key, county_fips = geography)

# --- VMoC brief rows ---------------------------------------------------------
vmoc <- read.csv(vmoc_path, colClasses = "character", na.strings = character(),
                 check.names = FALSE) %>%
  filter(iso3 == "USA")
vmoc_cols <- names(vmoc)

vmoc_rows <- vmoc %>%
  mutate(.name = ifelse(admin2 %in% names(VMOC_NAME_FIX), VMOC_NAME_FIX[admin2], admin2),
         key = norm(.name)) %>%
  left_join(state_lk, by = "admin1") %>%
  left_join(fips_lk, by = c("state", "key")) %>%
  select(-.name, -key, -state) %>%
  mutate(
    source = "vmoc_brief",
    as_of_date = format(coalesce(parse_as_of(data_as_of), as.Date(report_date)), "%Y-%m-%d"),
    source_url = ""
  )

year_cols <- grep("^cases_\\d{4}$", vmoc_cols, value = TRUE)

# --- Direct scraper rows -----------------------------------------------------
mapping <- read.csv(mapping_path, colClasses = "character") %>% filter(dataset == "county")
yearly_sources <- mapping %>% filter(append == "yes") %>% pull(source)
cumul_sources  <- mapping %>% filter(append == "mapped", vmoc_column == "cases_cumulative") %>% pull(source)

source_url_for <- function(abbr) {
  mi <- file.path(scraper_dir, abbr, "measure_info.json")
  if (!file.exists(mi)) return("")
  srcs <- jsonlite::read_json(mi)[["_sources"]]
  url <- if (length(srcs)) srcs[[1]][["url"]] else NULL
  if (is.null(url)) "" else url
}

read_county_file <- function(abbr) {
  f <- file.path(scraper_dir, abbr, "standard", "data_county.csv.gz")
  if (!file.exists(f)) return(NULL)
  df <- read.csv(gzfile(f), colClasses = "character")
  if (!nrow(df)) return(NULL)
  if (!"source_update_date" %in% names(df)) df$source_update_date <- NA_character_
  if (!"retrieved_date" %in% names(df)) df$retrieved_date <- NA_character_
  df$abbr <- abbr
  df
}

scraped <- bind_rows(lapply(c(yearly_sources, cumul_sources), read_county_file))

if (nrow(scraped)) {
  scraper_long <- scraped %>%
    mutate(
      value = suppressWarnings(as.numeric(value)),
      year = substr(time, 1, 4),
      # time = YYYY-12-31 is a year total, any other date is YTD as of that
      # date; date each snapshot by the upstream update date when known.
      as_of_date = ifelse(is.na(source_update_date) | !nzchar(source_update_date) |
                            source_update_date == "NA", time, source_update_date),
      retrieved_date = ifelse(retrieved_date == "NA", NA_character_, retrieved_date),
      col = ifelse(abbr %in% cumul_sources, "cases_cumulative", paste0("cases_", year))
    ) %>%
    filter(!is.na(value), col %in% c(year_cols, "cases_cumulative")) %>%
    # Several readings of the same county/column in one snapshot: keep the latest
    group_by(abbr, geography, as_of_date, col) %>%
    arrange(time, .by_group = TRUE) %>%
    slice_tail(n = 1) %>%
    ungroup()

  first_retrieved <- scraper_long %>%
    filter(!is.na(retrieved_date), nzchar(retrieved_date)) %>%
    group_by(abbr, geography, as_of_date) %>%
    summarise(retrieved_date = sort(retrieved_date)[1], .groups = "drop")

  scraper_rows <- scraper_long %>%
    mutate(value = format(value, scientific = FALSE, trim = TRUE)) %>%
    select(abbr, geography, as_of_date, col, value) %>%
    pivot_wider(names_from = col, values_from = value) %>%
    left_join(first_retrieved, by = c("abbr", "geography", "as_of_date")) %>%
    left_join(county_names, by = c("geography" = "county_fips")) %>%
    mutate(
      county_fips = geography,
      country = "United States",
      iso3 = "USA",
      source = "direct_scraper",
      report_date = as_of_date,
      data_as_of = as_of_date,
      report_id = paste0("direct_", abbr, "_", as_of_date),
      source_url = vapply(abbr, source_url_for, character(1))
    ) %>%
    select(-abbr, -geography, -state)
} else {
  scraper_rows <- tibble()
}

unnamed <- scraper_rows %>% filter(is.na(admin2)) %>% distinct(county_fips)
if (nrow(unnamed)) warning("Scraper county FIPS not in all_fips: ",
                           paste(unnamed$county_fips, collapse = ", "))

# --- What each row counts ----------------------------------------------------
# Every VMoC brief county slide counts confirmed cases, except Florida's 2026
# slides (Feb-Jun 2026), whose footnote reads "136 confirmed cases throughout
# Florida and 14 probable cases in Collier County": Collier's counts there
# include its probable cases (FLHealthCHARTS, Dec 2026: 99 confirmed + 14
# probable). The other Florida counties had no probable cases. Checked
# 2026-12-16 against the slide text and the briefs' state totals.
DEF_CONFIRMED <- "Confirmed"
DEF_PROBABLE  <- "Confirmed + probable"
DEF_CUMUL     <- "Confirmed, 2025-26 combined"
COLLIER_NOTE  <- paste("VMoC brief counts for Collier County include its probable cases",
                       "(14 in 2026; Florida slide footnote). The direct scraper counts confirmed cases only,",
                       "so the two are not comparable.")
CUMUL_NOTE    <- "Source publishes county counts since its 2025 outbreak began, with no split by year (cases_cumulative only)."

combined <- bind_rows(vmoc_rows, scraper_rows) %>%
  mutate(
    collier_prob = source == "vmoc_brief" & admin1 == "Florida" & admin2 == "Collier" &
      !is.na(cases_2026) & nzchar(cases_2026),
    cumul_only = source == "direct_scraper" & !is.na(cases_cumulative) & nzchar(cases_cumulative) &
      (is.na(cases_2025) | !nzchar(cases_2025)) & (is.na(cases_2026) | !nzchar(cases_2026)),
    case_definition = case_when(collier_prob ~ DEF_PROBABLE, cumul_only ~ DEF_CUMUL, TRUE ~ DEF_CONFIRMED),
    case_definition_note = case_when(collier_prob ~ COLLIER_NOTE, cumul_only ~ CUMUL_NOTE, TRUE ~ "")
  ) %>%
  select(-collier_prob, -cumul_only)

# --- Combine -----------------------------------------------------------------
out_cols <- c(vmoc_cols, "case_definition", "case_definition_note", "county_fips",
              "source", "as_of_date", "retrieved_date", "source_url")
for (cc in setdiff(out_cols, names(combined))) combined[[cc]] <- NA_character_
combined <- combined %>%
  select(all_of(out_cols)) %>%
  mutate(across(everything(), ~ coalesce(as.character(.x), ""))) %>%
  arrange(admin1, admin2, as_of_date, desc(source == "vmoc_brief"), report_id)

write.csv(combined, out_path, row.names = FALSE, na = "")
message(sprintf(
  "Wrote %s: %d VMoC brief rows (%d without a FIPS match) + %d direct scraper rows (%d counties, %d jurisdictions).",
  out_path, nrow(vmoc_rows), sum(is.na(vmoc_rows$county_fips)), nrow(scraper_rows),
  n_distinct(scraper_rows$county_fips), n_distinct(sub("^direct_([a-z]+)_.*", "\\1", scraper_rows$report_id))
))
