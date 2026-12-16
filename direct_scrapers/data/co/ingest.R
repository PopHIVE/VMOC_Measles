# =============================================================================
# Colorado (CDPHE) Measles Data Ingestion
# Source: https://cdphe.colorado.gov/diseases-a-to-z/measles/2026-case-information
# Extracts:
#   - standard/data_state.csv.gz  (Total Colorado measles cases)
#   - standard/data_age.csv.gz    (Colorado measles cases by age group)
#   - standard/data_county.csv.gz (Colorado measles cases by county)
# =============================================================================

library(dplyr)
library(rvest)
library(stringr)
library(lubridate)

process <- dcf::dcf_process_record()

url <- "https://cdphe.colorado.gov/diseases-a-to-z/measles/2026-case-information"
raw_html_file <- "raw/co_measles.html"

resp <- httr::GET(
  url,
  httr::user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"),
  httr::timeout(60)
)
httr::stop_for_status(resp)
writeBin(httr::content(resp, "raw"), raw_html_file)

raw_state <- list(hash = unname(tools::md5sum(raw_html_file)))

# Dates recorded with every row:
#   source_update_date  the date the source page says the data were posted or
#                       last updated; NA when the page gives no date (the
#                       scrape date is never recorded in its place)
#   retrieved_date      the first scraper run that saw this value with this
#                       posting date; the scrapers run daily, so this is at
#                       most about a day after the data were posted
retrieved_date <- as.character(Sys.Date())
posting_date_missing <- FALSE
posting_date_fallback <- function() {
  # The page has no posting date: the scrape date stands in for the snapshot
  # `time`, and append_snapshot() leaves source_update_date blank
  posting_date_missing <<- TRUE
  retrieved_date
}

same_or_both_na <- function(a, b) (is.na(a) & is.na(b)) | (!is.na(a) & !is.na(b) & a == b)

append_snapshot <- function(new_df, path, key_cols) {
  new_df <- new_df %>%
    mutate(
      geography = as.character(geography),
      time = as.character(time),
      value = as.numeric(value),
      source_update_date = as.character(source_update_date)
    )
  if (posting_date_missing) {
    new_df$source_update_date[new_df$source_update_date %in% retrieved_date] <- NA_character_
  }
  new_df$retrieved_date <- retrieved_date
  old_df <- NULL
  if (file.exists(path)) {
    old_df <- tryCatch(
      vroom::vroom(path, show_col_types = FALSE, col_types = vroom::cols(.default = "c")),
      error = function(e) NULL
    )
  }
  if (is.null(old_df) || nrow(old_df) == 0) {
    return(new_df[do.call(order, new_df[key_cols]), , drop = FALSE])
  }
  old_df$value <- as.numeric(old_df$value)
  if (!"retrieved_date" %in% names(old_df)) old_df$retrieved_date <- NA_character_
  key_of <- function(df, cols) do.call(paste, c(lapply(df[cols], as.character), sep = "\r"))
  # A row already on file with the same value and posting date keeps the date
  # it was first retrieved
  m <- match(key_of(new_df, key_cols), key_of(old_df, key_cols))
  seen <- !is.na(m) &
    same_or_both_na(old_df$value[m], new_df$value) &
    same_or_both_na(old_df$source_update_date[m], new_df$source_update_date)
  new_df$retrieved_date[seen] <- old_df$retrieved_date[m[seen]]
  # Without a posting date, every change to the page would add a row dated by
  # the scrape. Skip it when its value matches the latest row on file for the
  # same series and year.
  if (posting_date_missing && "time" %in% key_cols) {
    grp <- setdiff(key_cols, "time")
    series_of <- function(df) paste(key_of(df, grp), substr(df$time, 1, 4), sep = "\r")
    latest <- old_df[!grepl("-12-31$", old_df$time), , drop = FALSE]
    latest <- latest[order(latest$time), , drop = FALSE]
    latest <- latest[!duplicated(series_of(latest), fromLast = TRUE), , drop = FALSE]
    j <- match(series_of(new_df), series_of(latest))
    repeat_row <- is.na(m) & is.na(new_df$source_update_date) &
      !grepl("-12-31$", new_df$time) & !is.na(j) &
      same_or_both_na(latest$value[j], new_df$value)
    new_df <- new_df[!repeat_row, , drop = FALSE]
  }
  combined <- bind_rows(old_df, new_df)
  combined <- combined[!duplicated(combined[key_cols], fromLast = TRUE), , drop = FALSE]
  combined[do.call(order, combined[key_cols]), , drop = FALSE]
}

if (!identical(process$raw_state, raw_state)) {
  doc <- read_html(raw_html_file, encoding = "UTF-8")
  page_text <- html_text2(doc)

  # Extract source update date (e.g., "Last updated: Nov. 4, 2026")
  upd_match <- str_match(page_text, "(?i)Last\\s+updated:?\\s*([A-Za-z]+\\.?\\s+\\d{1,2},?\\s+202\\d|\\d{1,2}/\\d{1,2}/202\\d)")[, 2]
  upd_clean <- str_replace_all(upd_match, "\\.", "")
  upd_date <- suppressWarnings(mdy(upd_clean))
  if (is.na(upd_date)) {
    lm_hdr <- httr::headers(resp)[["last-modified"]]
    upd_date <- if (!is.null(lm_hdr)) as.Date(httr::parse_http_date(lm_hdr)) else as.Date(posting_date_fallback())
  }
  source_update_date <- format(upd_date, "%Y-%m-%d")

  tables <- html_table(doc, fill = TRUE)

  # Load FIPS lookup
  all_fips <- vroom::vroom(
    "../../resources/all_fips.csv.gz",
    show_col_types = FALSE,
    col_types = list(geography = "c", geography_name = "c", state = "c")
  )
  co_counties <- all_fips %>%
    filter(nchar(geography) == 5, substr(geography, 1, 2) == "08") %>%
    mutate(county_clean = tolower(str_trim(sub(" County$", "", geography_name))))

  total_val <- NA_real_
  age_df <- NULL
  county_df <- NULL

  for (tbl in tables) {
    if (ncol(tbl) < 2 || nrow(tbl) == 0) next
    hdr <- tolower(str_trim(names(tbl)))

    if (any(grepl("^county", hdr)) && any(grepl("cases", hdr))) {
      c_col <- which(grepl("^county", hdr))[1]
      v_col <- which(grepl("cases", hdr))[1]
      tmp <- tibble(
        raw_name = str_trim(as.character(tbl[[c_col]])),
        raw_val  = as.character(tbl[[v_col]])
      ) %>%
        mutate(val = suppressWarnings(as.numeric(gsub("[^0-9.]", "", raw_val))))

      tot_row <- tmp %>% filter(tolower(raw_name) == "total", !is.na(val))
      if (nrow(tot_row) > 0 && is.na(total_val)) total_val <- tot_row$val[1]

      county_df <- tmp %>%
        filter(tolower(raw_name) != "total", !is.na(val)) %>%
        mutate(county_clean = tolower(sub(" County$", "", raw_name))) %>%
        left_join(co_counties, by = "county_clean") %>%
        filter(!is.na(geography)) %>%
        transmute(
          geography = geography,
          time = source_update_date,
          value = val,
          source_update_date = source_update_date
        )
    } else if (any(grepl("^age", hdr)) && any(grepl("cases", hdr))) {
      a_col <- which(grepl("^age", hdr))[1]
      v_col <- which(grepl("cases", hdr))[1]
      tmp <- tibble(
        age = str_trim(as.character(tbl[[a_col]])),
        raw_val = as.character(tbl[[v_col]])
      ) %>%
        mutate(val = suppressWarnings(as.numeric(gsub("[^0-9.]", "", raw_val))))

      tot_row <- tmp %>% filter(tolower(age) == "total", !is.na(val))
      if (nrow(tot_row) > 0 && is.na(total_val)) total_val <- tot_row$val[1]

      age_df <- tmp %>%
        filter(tolower(age) != "total", age != "", !is.na(val)) %>%
        transmute(
          geography = "08",
          time = source_update_date,
          age = age,
          value = val,
          source_update_date = source_update_date
        )
    }
  }

  if (is.na(total_val) && !is.null(county_df) && nrow(county_df) > 0) {
    total_val <- sum(county_df$value, na.rm = TRUE)
  }

  state_df <- tibble(
    geography = "08",
    time = source_update_date,
    value = as.numeric(total_val),
    source_update_date = source_update_date
  )

  state_out <- append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time"))
  vroom::vroom_write(state_out, "standard/data_state.csv.gz", delim = ",")

  if (!is.null(age_df) && nrow(age_df) > 0) {
    age_out <- append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age"))
    vroom::vroom_write(age_out, "standard/data_age.csv.gz", delim = ",")
  }

  if (!is.null(county_df) && nrow(county_df) > 0) {
    county_out <- append_snapshot(county_df, "standard/data_county.csv.gz", c("geography", "time"))
    vroom::vroom_write(county_out, "standard/data_county.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
