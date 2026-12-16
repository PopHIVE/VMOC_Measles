# =============================================================================
# Bundle: Direct Jurisdiction Measles Scrapers (bundle_measles)
# Combines standardized state, age, and county measles datasets across all 48
# US state/city public health jurisdiction scrapers into a single tall-format
# Parquet distribution file: dist/measles_direct.parquet
# =============================================================================

library(dplyr)
library(arrow)
library(vroom)

process <- dcf::dcf_process_record()

# Discover all standardized source files across sibling jurisdiction directories
data_root <- normalizePath("..", winslash = "/", mustWork = TRUE)
src_dirs <- sort(list.dirs(data_root, recursive = FALSE, full.names = FALSE))
src_dirs <- src_dirs[!grepl("^bundle_", src_dirs)]

discovered_files <- character()
for (sd in src_dirs) {
  sfiles <- sort(list.files(file.path(data_root, sd, "standard"), pattern = "^data_.*\\.csv\\.gz$"))
  if (length(sfiles) > 0) {
    discovered_files <- c(discovered_files, paste0(sd, "/standard/", sfiles))
  }
}

# Keep process.json source_files & source_state synchronized
sf_map <- setNames(
  replicate(length(discovered_files), list("measles_direct.parquet"), simplify = FALSE),
  discovered_files
)
process$source_files <- sf_map

# Load FIPS lookup for human-readable geography names and state postal codes
all_fips <- vroom::vroom(
  "../../resources/all_fips.csv.gz",
  show_col_types = FALSE,
  col_types = list(geography = "c", geography_name = "c", state = "c")
) %>%
  distinct(geography, .keep_all = TRUE) %>%
  bind_rows(
    tibble(geography = "3651000", geography_name = "New York City", state = "NY")
  ) %>%
  distinct(geography, .keep_all = TRUE)

rows_list <- vector("list", length(discovered_files))

for (i in seq_along(discovered_files)) {
  rel_path <- discovered_files[[i]]
  src_abbr <- sub("/.*$", "", rel_path)
  fname <- basename(rel_path)
  full_path <- file.path(data_root, rel_path)

  dataset_type <- case_when(
    fname == "data_state.csv.gz"  ~ "state",
    fname == "data_age.csv.gz"    ~ "age",
    fname == "data_county.csv.gz" ~ "county",
    TRUE                          ~ sub("^data_|\\.csv\\.gz$", "", fname)
  )

  df <- vroom::vroom(
    full_path,
    show_col_types = FALSE,
    col_types = vroom::cols(.default = "c"),
    altrep = FALSE
  )
  if (nrow(df) == 0) next

  if (!("age" %in% names(df))) {
    df$age <- "Total"
  }
  if (!("source_update_date" %in% names(df))) {
    df$source_update_date <- NA_character_
  }
  if (!("retrieved_date" %in% names(df))) {
    df$retrieved_date <- NA_character_
  }

  rows_list[[i]] <- df %>%
    transmute(
      geography = as.character(geography),
      time = as.character(time),
      dataset = dataset_type,
      age = if_else(is.na(age) | !nzchar(trimws(age)), "Total", trimws(as.character(age))),
      value = suppressWarnings(as.numeric(value)),
      source_update_date = as.character(source_update_date),
      retrieved_date = as.character(retrieved_date),
      source = src_abbr
    )
}

combined <- bind_rows(rows_list) %>%
  filter(!is.na(geography), nzchar(geography), !is.na(time), nzchar(time)) %>%
  left_join(all_fips, by = "geography") %>%
  mutate(
    geography_level = case_when(
      geography == "3651000" ~ "city",
      nchar(geography) == 2L ~ "state",
      nchar(geography) == 5L ~ "county",
      TRUE                   ~ "other"
    ),
    geography_name = coalesce(geography_name, geography),
    state = coalesce(state, toupper(source))
  ) %>%
  select(
    geography,
    geography_name,
    state,
    geography_level,
    dataset,
    time,
    age,
    value,
    source_update_date,
    retrieved_date,
    source
  ) %>%
  arrange(source, dataset, geography, time, age)

dir.create("dist", showWarnings = FALSE, recursive = TRUE)
arrow::write_parquet(
  combined,
  "dist/measles_direct.parquet",
  compression = "snappy"
)
message(sprintf(
  "Wrote %d rows across %d sources (%d files) to dist/measles_direct.parquet",
  nrow(combined), length(unique(combined$source)), length(discovered_files)
))

# Persist updated source_files map so dcf tracks all 108+ inputs
dcf::dcf_process_record(updated = process)
