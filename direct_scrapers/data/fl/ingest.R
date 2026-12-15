# =============================================================================
# Florida Measles Data Ingestion (FLHealthCHARTS / Merlin OLAP Report)
# Source: https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?rdReport=FrequencyMerlin.Frequency&FirstTime=True
# Agency: Florida Department of Health (FLHealthCHARTS / Merlin)
# =============================================================================

library(dplyr)
library(rvest)
library(stringr)
library(lubridate)
library(httr2)

process <- dcf::dcf_process_record()

`%||%` <- function(a, b) if (!is.null(a)) a else b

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


ua_str <- "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

# 1. Fetch entry page to determine Florida DOH's exact MMWR reporting cutoff date
r_entry <- request("https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?rdReport=FrequencyMerlin.Frequency&FirstTime=True") %>%
  req_user_agent(ua_str) %>%
  req_timeout(60) %>%
  req_perform()
entry_html <- resp_body_string(r_entry)

m_max <- str_match(entry_html, "ValidateSearchCriteria\\([^)]*,\\s*&quot;(\\d{1,2}/\\d{1,2}/\\d{4})&quot;\\)")[, 2]
if (is.na(m_max)) {
  m_max <- str_match(entry_html, "ValidateSearchCriteria\\([^)]*,\\s*\"(\\d{1,2}/\\d{1,2}/\\d{4})\"\\)")[, 2]
}
base_dt <- if (!is.na(m_max)) mdy(m_max) else Sys.Date()
# Mirror custom.js daysBack calculation for last completed MMWR week
wk_day <- as.POSIXlt(base_dt)$wday # 0=Sun..6=Sat
days_back <- c(8L, 9L, 10L, 11L, 5L, 6L, 7L)[wk_day + 1L]
cutoff_dt <- base_dt - days_back
src_date <- format(cutoff_dt, "%Y-%m-%d")
# Without Merlin's latest-data date the cutoff is worked out from the run
# date, which says nothing about when the data were posted
if (is.na(m_max)) posting_date_missing <- TRUE
fl_posted <- if (is.na(m_max)) NA_character_ else src_date
end_dt_param <- format(cutoff_dt, "%m/%d/%Y")

extract_rdform <- function(html_txt) {
  doc <- read_html(html_txt)
  inps <- html_elements(doc, "form[name='rdForm'] input")
  res <- list()
  for (inp in inps) {
    nm <- html_attr(inp, "name")
    val <- html_attr(inp, "value")
    if (!is.na(nm) && nzchar(nm)) {
      res[[length(res) + 1]] <- if (is.na(val)) "" else val
      names(res)[length(res)] <- nm
    }
  }
  res
}

query_fl_dimension <- function(dim_name, end_str) {
  cj <- tempfile(fileext = ".cookies")
  on.exit(unlink(cj), add = TRUE)

  request("https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?rdReport=FrequencyMerlin.Frequency&FirstTime=True") %>%
    req_user_agent(ua_str) %>%
    req_cookie_preserve(cj) %>%
    req_timeout(60) %>%
    req_perform()

  grid_url <- paste0(
    "https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?",
    "rdReport=FrequencyMerlin.FrequencyReport_DimensionGrid",
    "&chkList_AcquiredStatus=1%2c2%2c3%2c9",
    "&chkList_AgeGroup=00-04%2c05-09%2c10-14%2c15-19%2c20-24%2c25-29%2c30-34%2c35-39%2c40-44%2c45-49%2c50-54%2c55-59%2c60-64%2c65-69%2c70-74%2c75-79%2c80-84%2c85%2b",
    "&chkList_County=", paste(1:67, collapse = "%2c"),
    "&chkList_Diseases=45",
    # Confirmed only, to match the CDC / VMoC confirmed-case definition used by the
    # other scrapers (CONFIRMED,PROBABLE gave 164 vs 150 confirmed + 14 probable).
    "&chkList_DiseaseStatus=CONFIRMED",
    "&rdDgReset=True",
    "&txtCounties=&txtDateFrom=01%2f01%2f2025&txtDiseases=&txtEndDt=", URLencode(end_str, reserved = TRUE),
    "&rdSubReport=True&rdResizeFrame=True"
  )
  r1 <- request(grid_url) %>% req_user_agent(ua_str) %>% req_cookie_preserve(cj) %>% req_timeout(60) %>% req_perform()
  f1 <- extract_rdform(resp_body_string(r1))

  dim_enc <- URLencode(paste0("[", dim_name, "]"), reserved = TRUE)
  pos_enc <- URLencode(paste0("[", dim_name, "].[  ]"), reserved = TRUE)
  u_left <- paste0(
    "https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?rdReport=FrequencyMerlin.FrequencyReport_DimensionGrid",
    "&rdOgCommand=DimAddLeft&rdOgCommandID=1128&rdOlapDim=", dim_enc,
    "&rdDrilldownPosition=", pos_enc,
    "&rdOlapTableID=otOlapGrid&LinkHref=True&rdSubmitScroll&rdKeepShowElements=True"
  )
  r2 <- do.call(req_body_form, c(list(.req = request(u_left) %>% req_user_agent(ua_str) %>% req_cookie_preserve(cj) %>% req_timeout(60)), f1)) %>% req_perform()
  f2 <- extract_rdform(resp_body_string(r2))

  yr_enc <- URLencode("[Reported Year]", reserved = TRUE)
  yr_pos <- URLencode("[Reported Year].[  ]", reserved = TRUE)
  u_top <- paste0(
    "https://www.flhealthcharts.gov/ChartsReports/rdPage.aspx?rdReport=FrequencyMerlin.FrequencyReport_DimensionGrid",
    "&rdOgCommand=DimAddTop&rdOgCommandID=1130&rdOlapDim=", yr_enc,
    "&rdDrilldownPosition=", yr_pos,
    "&rdOlapTableID=otOlapGrid&LinkHref=True&rdSubmitScroll&rdKeepShowElements=True"
  )
  r3 <- do.call(req_body_form, c(list(.req = request(u_top) %>% req_user_agent(ua_str) %>% req_cookie_preserve(cj) %>% req_timeout(60)), f2)) %>% req_perform()
  resp_body_string(r3)
}

f_cty <- "raw/fl_merlin_county.html"
f_age <- "raw/fl_merlin_age.html"
writeLines(query_fl_dimension("County", end_dt_param), f_cty, useBytes = TRUE)
writeLines(query_fl_dimension("Age Group", end_dt_param), f_age, useBytes = TRUE)

raw_state <- list(cutoff = src_date, hash = unname(tools::md5sum(c(f_cty, f_age))))

parse_fl_olap <- function(html_path) {
  doc <- read_html(html_path, encoding = "UTF-8")
  ot <- html_element(doc, "table#otOlapGrid")
  if (is.na(ot)) return(list(years = character(), totals = numeric(), rows = tibble()))
  trs <- html_elements(ot, "tr")
  if (length(trs) < 4) return(list(years = character(), totals = numeric(), rows = tibble()))

  hdr_cells <- str_squish(html_text2(html_elements(trs[[1]], "th, td")))
  yrs <- hdr_cells[grepl("^20\\d{2}$", hdr_cells)]
  ny <- length(yrs)
  if (ny == 0) return(list(years = character(), totals = numeric(), rows = tibble()))

  tot_vec <- rep(0, ny)
  out_rows <- list()

  for (i in 3:length(trs)) {
    # Direct child cells only to avoid nested sub-table duplication
    tds <- xml2::xml_find_all(trs[[i]], "./th|./td")
    if (length(tds) < (1 + ny)) next
    txts <- str_squish(html_text2(tds))
    lbl <- txts[1]
    val_cells <- tail(txts, ny)
    nums <- suppressWarnings(as.numeric(gsub(",", "", val_cells)))
    nums[is.na(nums)] <- 0

    if (!nzchar(lbl) && length(tds) >= (2 + ny)) {
      tot_vec <- nums
    } else if (nzchar(lbl) && !grepl("^(Counts|County|Age Group)$", lbl)) {
      for (yi in seq_len(ny)) {
        out_rows[[length(out_rows) + 1]] <- tibble(label = lbl, year = yrs[yi], value = nums[yi])
      }
    }
  }
  list(years = yrs, totals = tot_vec, rows = bind_rows(out_rows))
}

if (!identical(process$raw_state, raw_state)) {
  cur_yr <- substr(src_date, 1, 4)
  cty_parsed <- parse_fl_olap(f_cty)
  age_parsed <- parse_fl_olap(f_age)

  if (length(cty_parsed$years) > 0) {
    state_df <- tibble(
      year = cty_parsed$years,
      value = cty_parsed$totals
    ) %>%
      mutate(time = ifelse(year == cur_yr, src_date, paste0(year, "-12-31"))) %>%
      transmute(geography = "12", time = time, value = value, source_update_date = fl_posted)
    vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")
  }

  if (nrow(cty_parsed$rows) > 0) {
    lk <- load_county_lookup("12")
    cty_df <- cty_parsed$rows %>%
      filter(value > 0) %>%
      mutate(county_clean = clean_county_key(label)) %>%
      inner_join(lk, by = "county_clean") %>%
      mutate(time = ifelse(year == cur_yr, src_date, paste0(year, "-12-31"))) %>%
      group_by(geography, time) %>%
      summarize(value = sum(value, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = geography, time = time, value = value, source_update_date = fl_posted)
    vroom::vroom_write(append_snapshot(cty_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  if (nrow(age_parsed$rows) > 0) {
    age_df <- age_parsed$rows %>%
      filter(value > 0) %>%
      mutate(time = ifelse(year == cur_yr, src_date, paste0(year, "-12-31"))) %>%
      group_by(time, label) %>%
      summarize(value = sum(value, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = "12", time = time, age = label, value = value, source_update_date = fl_posted)
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
