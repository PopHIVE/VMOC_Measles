# =============================================================================
# New York State (Excluding/Including NYSDOH Regional View) Measles Data Ingestion
# Source: https://www.health.ny.gov/diseases/communicable/measles/data.htm
# Agency: New York State Department of Health (NYSDOH)
# =============================================================================

library(dplyr)
library(stringr)
library(lubridate)

process <- dcf::dcf_process_record()

`%||%` <- function(a, b) if (!is.null(a)) a else b

append_snapshot <- function(new_df, path, key_cols) {
  new_df <- new_df %>%
    mutate(
      geography = as.character(geography),
      time = as.character(time),
      value = as.numeric(value),
      source_update_date = as.character(source_update_date)
    )
  if (file.exists(path)) {
    old_df <- tryCatch(
      vroom::vroom(path, show_col_types = FALSE, col_types = vroom::cols(.default = "c")),
      error = function(e) NULL
    )
    if (!is.null(old_df) && nrow(old_df) > 0) {
      old_df$value <- as.numeric(old_df$value)
      combined <- bind_rows(old_df, new_df)
      combined <- combined[!duplicated(combined[key_cols], fromLast = TRUE), , drop = FALSE]
      return(combined[do.call(order, combined[key_cols]), , drop = FALSE])
    }
  }
  new_df[do.call(order, new_df[key_cols]), , drop = FALSE]
}

clean_county_key <- function(x) {
  x <- as.character(x)
  x_ascii <- suppressWarnings(iconv(x, from = "UTF-8", to = "ASCII//TRANSLIT"))
  x <- ifelse(is.na(x_ascii), x, x_ascii)
  x <- tolower(str_trim(x))
  x <- sub(" county$", "", x)
  x <- sub(" parish$", "", x)
  x <- sub(" borough$", "", x)
  x <- sub(" census area$", "", x)
  x <- sub(" municipality$", "", x)
  x <- sub(" city and borough$", "", x)
  x <- gsub("^st\\.?\\s+", "saint ", x)
  x <- gsub("^ste\\.?\\s+", "sainte ", x)
  x <- gsub("[^a-z0-9 ]", "", x)
  str_squish(x)
}

load_county_lookup <- function(state_fips) {
  all_fips <- vroom::vroom(
    "../../resources/all_fips.csv.gz",
    show_col_types = FALSE,
    col_types = list(geography = "c", geography_name = "c", state = "c")
  )
  all_fips %>%
    filter(nchar(geography) == 5, substr(geography, 1, 2) == state_fips) %>%
    mutate(county_clean = clean_county_key(geography_name))
}


ua <- httr::user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36")

r_meta <- httr::GET("https://public.tableau.com/profile/api/single_workbook/MeaslesDashboard_17894904852660", ua, httr::timeout(60))
httr::stop_for_status(r_meta)
f_meta <- "raw/ny_workbook_meta.json"
writeBin(httr::content(r_meta, "raw"), f_meta)

fetch_gz_csv <- function(url, gz_dest) {
  resp <- httr::GET(url, ua, httr::timeout(60))
  httr::stop_for_status(resp)
  txt <- httr::content(resp, "text", encoding = "UTF-8")
  con <- gzfile(gz_dest, "wb")
  writeLines(txt, con, useBytes = TRUE)
  close(con)
}

f_tot <- "raw/ny_cases_over_time.csv.gz"
f_reg <- "raw/ny_regional_cases.csv.gz"
fetch_gz_csv("https://public.tableau.com/views/MeaslesDashboard-Casesovertime/CasesoverTime.csv?:showVizHome=no", f_tot)
fetch_gz_csv("https://public.tableau.com/views/MeaslesDashboard_17894904852660/RegionalCases.csv?:showVizHome=no", f_reg)

raw_state <- list(hash = unname(tools::md5sum(c(f_meta, f_tot, f_reg))))

if (!identical(process$raw_state, raw_state)) {
  meta_j <- jsonlite::read_json(f_meta)
  pub_ms <- suppressWarnings(as.numeric(meta_j$lastPublishDate %||% meta_j$updatedAt))
  src_date <- if (!is.na(pub_ms) && pub_ms > 1e11) {
    format(as.POSIXct(pub_ms / 1000, origin = "1970-01-01", tz = "UTC"), "%Y-%m-%d")
  } else {
    format(Sys.Date(), "%Y-%m-%d")
  }

  tot_csv <- vroom::vroom(f_tot, show_col_types = FALSE, col_types = vroom::cols(.default = "c"))
  reg_csv <- vroom::vroom(f_reg, show_col_types = FALSE, col_types = vroom::cols(.default = "c"))

  # Extract total cases from CasesoverTime.csv or sum of RegionalCases.csv
  tot_val <- NA_real_
  nms_tot <- tolower(names(tot_csv))
  if ("measure names" %in% nms_tot && "measure values" %in% nms_tot) {
    mn_col <- names(tot_csv)[match("measure names", nms_tot)]
    mv_col <- names(tot_csv)[match("measure values", nms_tot)]
    tot_rows <- tot_csv %>% filter(grepl("total\\s*cases", .data[[mn_col]], ignore.case = TRUE))
    if (nrow(tot_rows) > 0) {
      tot_val <- max(suppressWarnings(as.numeric(gsub(",", "", tot_rows[[mv_col]]))), na.rm = TRUE)
    }
  }
  if (is.na(tot_val) || is.infinite(tot_val)) {
    val_col <- names(tot_csv)[grepl("total|case|value", nms_tot)][1]
    if (!is.na(val_col)) {
      vals <- suppressWarnings(as.numeric(gsub(",", "", tot_csv[[val_col]])))
      if (any(!is.na(vals))) tot_val <- max(vals, na.rm = TRUE)
    }
  }

  lk <- load_county_lookup("36")
  nms_reg <- tolower(names(reg_csv))
  cty_col <- names(reg_csv)[grepl("county", nms_reg)][1]
  mn_reg <- names(reg_csv)[match("measure names", nms_reg)]
  mv_reg <- names(reg_csv)[match("measure values", nms_reg)]

  cty_df <- tibble()
  if (!is.na(cty_col) && !is.na(mn_reg) && !is.na(mv_reg)) {
    cty_clean_df <- reg_csv %>%
      filter(grepl("^total\\s*cases$", str_trim(.data[[mn_reg]]), ignore.case = TRUE)) %>%
      mutate(
        county_clean = clean_county_key(.data[[cty_col]]),
        val = suppressWarnings(as.numeric(gsub(",", "", .data[[mv_reg]])))
      ) %>%
      filter(!is.na(val))

    if (is.na(tot_val) || is.infinite(tot_val)) {
      tot_val <- sum(cty_clean_df$val, na.rm = TRUE)
    }

    cty_df <- cty_clean_df %>%
      inner_join(lk, by = "county_clean") %>%
      group_by(geography) %>%
      summarize(value = max(val, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = geography, time = src_date, value = value, source_update_date = src_date)
  }

  state_df <- tibble(
    geography = "36",
    time = src_date,
    value = tot_val,
    source_update_date = src_date
  )
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  if (nrow(cty_df) > 0) {
    vroom::vroom_write(append_snapshot(cty_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
