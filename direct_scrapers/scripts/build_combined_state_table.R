# =============================================================================
# Combined state case table: VMoC briefs + direct jurisdiction scrapers
#
# Writes data/tables/us_state_cases_combined.csv, which holds:
#   * every row of data/tables/us_state_cases_by_report.csv, unchanged
#     (source = "vmoc_brief"), and
#   * one row per jurisdiction per upstream update date from the direct
#     scrapers (source = "direct_scraper"), filling only the
#     cases_YYYY_confirmed columns.
#
# Only scraper datasets marked append = "yes" for the state dataset in
# direct_scrapers/vmoc_mapping.csv are used, and only years that already have
# a cases_YYYY_confirmed column in the VMoC table. Probable cases, deaths,
# hospitalizations and the other VMoC columns are left blank on scraper rows:
# the scrapers do not collect them.
#
# Four columns are added at the end of the VMoC layout:
#   source      vmoc_brief | direct_scraper
#   as_of_date  ISO date the counts are as of (VMoC data_as_of parsed, falling
#               back to report_date; scraper source_update_date, i.e. the date
#               the site posted the data, else the snapshot time)
#   retrieved_date  scraper rows: first date the scraper saw the snapshot
#   source_url  upstream page for scraper rows
#
# The VMoC table is never modified. Run from the repository root:
#   Rscript direct_scrapers/scripts/build_combined_state_table.R
# =============================================================================

suppressPackageStartupMessages({
  library(dplyr)
  library(tidyr)
})

vmoc_path    <- "data/tables/us_state_cases_by_report.csv"
mapping_path <- "direct_scrapers/vmoc_mapping.csv"
scraper_dir  <- "direct_scrapers/data"
out_path     <- "data/tables/us_state_cases_combined.csv"

stopifnot(file.exists(vmoc_path), file.exists(mapping_path), dir.exists(scraper_dir))

# --- VMoC brief rows ---------------------------------------------------------
vmoc <- read.csv(vmoc_path, colClasses = "character", na.strings = character(),
                 check.names = FALSE)
vmoc_cols <- names(vmoc)

parse_as_of <- function(x) {
  d <- suppressWarnings(lubridate::parse_date_time(
    x, orders = c("Ymd", "mdY", "BdY", "dBY", "dbY", "bdY"), quiet = TRUE
  ))
  as.Date(d)
}

vmoc_rows <- vmoc %>%
  mutate(
    source = "vmoc_brief",
    as_of_date = coalesce(parse_as_of(data_as_of), as.Date(report_date)),
    as_of_date = format(as_of_date, "%Y-%m-%d"),
    source_url = ""
  )

# Jurisdiction names / FIPS as the VMoC table codes them (NYC = "NYC", 3651000)
vmoc_geo <- vmoc %>%
  distinct(state_abbr, state, fips) %>%
  group_by(state_abbr) %>%
  slice(1) %>%
  ungroup()

confirmed_years <- sub("^cases_(\\d{4})_confirmed$", "\\1",
                       grep("^cases_\\d{4}_confirmed$", vmoc_cols, value = TRUE))

# --- Direct scraper rows -----------------------------------------------------
mapping <- read.csv(mapping_path, colClasses = "character")
use_sources <- mapping %>%
  filter(dataset == "state", append == "yes") %>%
  pull(source)

source_url_for <- function(abbr) {
  mi <- file.path(scraper_dir, abbr, "measure_info.json")
  if (!file.exists(mi)) return("")
  srcs <- jsonlite::read_json(mi)[["_sources"]]
  url <- if (length(srcs)) srcs[[1]][["url"]] else NULL
  if (is.null(url)) "" else url
}

read_state_file <- function(abbr) {
  f <- file.path(scraper_dir, abbr, "standard", "data_state.csv.gz")
  if (!file.exists(f)) return(NULL)
  df <- read.csv(gzfile(f), colClasses = "character")
  if (!nrow(df)) return(NULL)
  if (!"source_update_date" %in% names(df)) df$source_update_date <- NA_character_
  if (!"retrieved_date" %in% names(df)) df$retrieved_date <- NA_character_
  df$abbr <- abbr
  df
}

scraped <- bind_rows(lapply(use_sources, read_state_file))

if (nrow(scraped)) {
  scraper_long <- scraped %>%
    mutate(
      value = suppressWarnings(as.numeric(value)),
      year = substr(time, 1, 4),
      # time = YYYY-12-31 is a year total, any other date is YTD as of that
      # date; date each snapshot by the upstream update date when known.
      as_of_date = ifelse(is.na(source_update_date) | !nzchar(source_update_date),
                          time, source_update_date),
      state_abbr = toupper(abbr)
    ) %>%
    filter(!is.na(value), year %in% confirmed_years) %>%
    # Several readings of the same year in one snapshot: keep the latest one
    group_by(state_abbr, abbr, as_of_date, year) %>%
    arrange(time, .by_group = TRUE) %>%
    slice_tail(n = 1) %>%
    ungroup()

  # earliest date the scraper retrieved any value in the snapshot
  first_retrieved <- scraper_long %>%
    filter(!is.na(retrieved_date), nzchar(retrieved_date)) %>%
    group_by(state_abbr, as_of_date) %>%
    summarise(retrieved_date = sort(retrieved_date)[1], .groups = "drop")

  scraper_rows <- scraper_long %>%
    mutate(col = paste0("cases_", year, "_confirmed"),
           value = format(value, scientific = FALSE, trim = TRUE)) %>%
    select(state_abbr, abbr, as_of_date, col, value) %>%
    pivot_wider(names_from = col, values_from = value) %>%
    left_join(first_retrieved, by = c("state_abbr", "as_of_date")) %>%
    left_join(vmoc_geo, by = "state_abbr") %>%
    mutate(
      source = "direct_scraper",
      data_as_of = as_of_date,
      report_id = paste0("direct_", abbr, "_", as_of_date),
      source_url = vapply(abbr, source_url_for, character(1))
    ) %>%
    select(-abbr)
} else {
  scraper_rows <- tibble()
}

# --- Combine -----------------------------------------------------------------
out_cols <- c(vmoc_cols, "source", "as_of_date", "retrieved_date", "source_url")

combined <- bind_rows(vmoc_rows, scraper_rows)
for (cc in setdiff(out_cols, names(combined))) combined[[cc]] <- NA_character_
combined <- combined %>%
  select(all_of(out_cols)) %>%
  mutate(across(everything(), ~ coalesce(as.character(.x), ""))) %>%
  arrange(state_abbr, as_of_date, desc(source == "vmoc_brief"), report_id)

write.csv(combined, out_path, row.names = FALSE, na = "")
message(sprintf(
  "Wrote %s: %d VMoC brief rows + %d direct scraper rows (%d jurisdictions).",
  out_path, nrow(vmoc_rows), nrow(scraper_rows),
  length(unique(scraper_rows$state_abbr))
))
