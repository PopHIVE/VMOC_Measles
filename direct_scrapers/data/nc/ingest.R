# =============================================================================
# North Carolina Measles Data Ingestion
# Source: https://www.dph.ncdhhs.gov/programs/epidemiology/communicable-disease/infectious-respiratory-diseases/measles-rubeola/measles-cases-and-outbreaks-north-carolina
# Agency: North Carolina Department of Health and Human Services (NCDHHS)
# =============================================================================

library(dplyr)
library(rvest)
library(stringr)
library(lubridate)

process <- dcf::dcf_process_record()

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

fetch_html_attempts <- function(url, dest) {
  resp <- tryCatch(
    httr::GET(
      url,
      httr::user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
      httr::timeout(60)
    ),
    error = function(e) NULL
  )
  redact_tokens <- function(p) {
    if (file.exists(p)) {
      txt <- tryCatch(paste(readLines(p, warn = FALSE, encoding = "UTF-8"), collapse = "\n"), error = function(e) NULL)
      if (!is.null(txt) && grepl("[ps]k\\.eyJ[A-Za-z0-9._-]{20,}", txt)) {
        writeLines(gsub("[ps]k\\.eyJ[A-Za-z0-9._-]{20,}", "REDACTED_MAPBOX_TOKEN", txt), p, useBytes = TRUE)
      }
    }
  }
  if (!is.null(resp) && httr::status_code(resp) == 200) {
    writeBin(httr::content(resp, "raw"), dest)
    redact_tokens(dest)
    return(httr::headers(resp)[["last-modified"]])
  }
  # Fallback for servers with strict TLS/WAF rules (e.g., healthy.arkansas.gov, mass.gov)
  if (.Platform$OS.type == "windows") {
    ps_cmd <- sprintf(
      "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; $r = Invoke-WebRequest -Uri '%s' -UseBasicParsing -UserAgent 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36' -TimeoutSec 45; [IO.File]::WriteAllText('%s', $r.Content, [Text.Encoding]::UTF8)",
      url, normalizePath(dest, winslash = "/", mustWork = FALSE)
    )
    system2("powershell", c("-NoProfile", "-Command", ps_cmd), stdout = FALSE, stderr = FALSE)
  } else {
    system2(
      "curl",
      c(
        "-fsSL", "--tlsv1.2", "--retry", "2", "--max-time", "45",
        "-A", shQuote("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
        "-o", shQuote(dest), shQuote(url)
      ),
      stdout = FALSE, stderr = FALSE
    )
  }
  if (!file.exists(dest) || file.info(dest)$size < 200) {
    # Final fallback via chromote headless browser
    if (.Platform$OS.type != "windows") {
      chromote::set_chrome_args(c("--headless", "--no-sandbox", "--disable-gpu", "--disable-dev-shm-usage"))
    }
    b <- chromote::ChromoteSession$new()
    on.exit(tryCatch(b$close(), error = function(e) NULL), add = TRUE)
    b$Network$setUserAgentOverride(userAgent = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
    b$Page$navigate(url, wait_ = FALSE)
    Sys.sleep(7)
    html_str <- b$Runtime$evaluate("document.documentElement.outerHTML")$result$value
    writeLines(html_str, dest, useBytes = TRUE)
  }
  redact_tokens(dest)
  NULL
}

# Downloads to a new temporary file, so a failed download can never be mistaken
# for the copy of the page already saved in raw/. That copy is replaced only when
# a real page comes back; otherwise the source fails and is reported as not updated.
fetch_html_resilient <- function(url, dest) {
  tmp <- tempfile(fileext = ".html")
  on.exit(unlink(tmp))
  last_modified <- fetch_html_attempts(url, tmp)
  if (!file.exists(tmp) || file.info(tmp)$size == 0) {
    stop("could not download ", url)
  }
  blocked <- "<title>\\s*(access denied|403|forbidden|just a moment|attention required|request rejected)|id=\"main-frame-error\""
  if (any(grepl(blocked, readLines(tmp, warn = FALSE), ignore.case = TRUE, useBytes = TRUE))) {
    stop("blocked or error page returned by ", url)
  }
  file.copy(tmp, dest, overwrite = TRUE)
  last_modified
}

load_county_lookup <- function(state_fips) {
  all_fips <- vroom::vroom(
    "../../resources/all_fips.csv.gz",
    show_col_types = FALSE,
    col_types = list(geography = "c", geography_name = "c", state = "c")
  )
  all_fips %>%
    filter(nchar(geography) == 5, substr(geography, 1, 2) == state_fips) %>%
    mutate(
      county_clean = tolower(str_trim(geography_name)),
      county_clean = sub(" county$", "", county_clean),
      county_clean = sub(" parish$", "", county_clean),
      county_clean = sub(" borough$", "", county_clean),
      county_clean = sub(" census area$", "", county_clean),
      county_clean = sub(" municipality$", "", county_clean),
      county_clean = sub(" city and borough$", "", county_clean),
      county_clean = gsub("^st\\.\\s+", "saint ", county_clean),
      county_clean = gsub("[^a-z0-9 ]", "", county_clean),
      county_clean = str_squish(county_clean)
    )
}

clean_county_key <- function(x) {
  x <- tolower(str_trim(as.character(x)))
  x <- sub(" county$", "", x)
  x <- sub(" parish$", "", x)
  x <- sub(" borough$", "", x)
  x <- sub(" municipality$", "", x)
  x <- gsub("^st\\.\\s+", "saint ", x)
  x <- gsub("[^a-z0-9 ]", "", x)
  str_squish(x)
}

extract_meta_or_hdr_date <- function(doc, page_text, last_mod_hdr = NULL) {
  # Check common date text patterns first
  pats <- c(
    "(?i)(?:last\\s+updated?|updated\\s+on|data\\s+last\\s+updated|current\\s+outbreak\\s+as\\s+of|data\\s+as\\s+of|report\\s+date|as\\s+of\\s+(?:12pm\\s+on\\s+)?|measles\\s+update\\s*\\(|updated:?\\s*)([A-Za-z]+\\.?\\s+\\d{1,2},?\\s+202\\d|\\d{1,2}[./-]\\d{1,2}[./-]\\d{2,4})"
  )
  for (p in pats) {
    m <- str_match(page_text, p)[, 2]
    if (!is.na(m)) {
      m_clean <- gsub("\\.", "/", m)
      d <- suppressWarnings(lubridate::mdy(m_clean))
      if (!is.na(d) && lubridate::year(d) >= 2024 && lubridate::year(d) <= 2027) {
        return(format(d, "%Y-%m-%d"))
      }
    }
  }
  # Check HTML meta tags
  metas <- rvest::html_elements(doc, "meta")
  for (mt in metas) {
     nm <- tolower(paste(rvest::html_attr(mt, "name"), rvest::html_attr(mt, "property")))
     ct <- rvest::html_attr(mt, "content")
     if (!is.na(ct) && grepl("modified|published|date", nm)) {
       d <- tryCatch(as.Date(substr(ct, 1, 10)), error = function(e) as.Date(NA))
       if (is.na(d)) d <- suppressWarnings(lubridate::mdy(ct))
       if (!is.na(d) && lubridate::year(d) >= 2024 && lubridate::year(d) <= 2027) {
         return(format(d, "%Y-%m-%d"))
       }
     }
  }
  if (!is.null(last_mod_hdr)) {
    d <- tryCatch(as.Date(httr::parse_http_date(last_mod_hdr)), error = function(e) as.Date(NA))
    if (!is.na(d)) return(format(d, "%Y-%m-%d"))
  }
  NA_character_
}


url <- "https://www.dph.ncdhhs.gov/programs/epidemiology/communicable-disease/infectious-respiratory-diseases/measles-rubeola/measles-cases-and-outbreaks-north-carolina"
raw_html <- "raw/nc_measles.html"
lm_hdr <- fetch_html_resilient(url, raw_html)

doc <- read_html(raw_html, encoding = "UTF-8")
hrefs <- html_attr(html_elements(doc, "a"), "href")
csv_rel <- hrefs[!is.na(hrefs) & grepl("tablefield/export/.*/field_map_data", hrefs)][1]
raw_csv_gz <- "raw/nc_counties.csv.gz"
if (!is.na(csv_rel)) {
  csv_url <- if (grepl("^http", csv_rel)) csv_rel else paste0("https://www.dph.ncdhhs.gov", csv_rel)
  tmp_csv <- tempfile(fileext = ".csv")
  fetch_html_resilient(csv_url, tmp_csv)
  if (file.exists(tmp_csv) && file.info(tmp_csv)$size > 50) {
    con_out <- gzfile(raw_csv_gz, "wb")
    writeBin(readBin(tmp_csv, "raw", file.info(tmp_csv)$size), con_out)
    close(con_out)
  }
  unlink(tmp_csv)
}

raw_files <- c(raw_html, if (file.exists(raw_csv_gz)) raw_csv_gz else NULL)
raw_state <- list(hash = unname(tools::md5sum(raw_files)))

if (!identical(process$raw_state, raw_state)) {
  txt <- html_text2(doc)
  src_date <- extract_meta_or_hdr_date(doc, txt, lm_hdr)
  if (is.na(src_date)) {
    # Fallback to week mentioned on page (e.g. "week of Nov. 16")
    m_wk <- str_match(txt, "(?i)week\\s+of\\s+([A-Za-z]+\\.?\\s+\\d{1,2})")[, 2]
    if (!is.na(m_wk)) src_date <- format(mdy(paste(gsub("\\.", "", m_wk), "2026")), "%Y-%m-%d")
  }
  if (is.na(src_date)) src_date <- posting_date_fallback()

  tables <- html_table(doc, fill = TRUE)
  tot_val <- NA_real_
  age_df <- NULL

  for (tb in tables) {
    nms <- tolower(str_trim(names(tb)))
    if (any(grepl("age", nms)) && ncol(tb) >= 2) {
      tmp <- tibble(
        age = str_trim(as.character(tb[[1]])),
        val = suppressWarnings(as.numeric(gsub("[^0-9.]", "", as.character(tb[[2]]))))
      ) %>% filter(!is.na(val))
      trow <- tmp %>% filter(tolower(age) == "total")
      if (nrow(trow) > 0) tot_val <- trow$val[1]
      age_df <- tmp %>%
        filter(tolower(age) != "total") %>%
        transmute(geography = "37", time = src_date, age = age, value = val, source_update_date = src_date)
    }
  }
  if (is.na(tot_val)) {
    tot_val <- as.numeric(str_match(txt, "(?i)(\\d+)\\s+cases\\s+of\\s+measles\\s+reported\\s+in\\s+\\d+\\s+NC\\s+counties")[, 2])
  }

  # The dashboard's case count is not a calendar-year count: it covers the
  # "increase in measles cases seen from December 2025 through February 2026"
  # (24 cases, by date of symptom onset). One of those cases is from 2025: the
  # Polk County child whose symptoms began before Christmas 2025, which NCDHHS
  # called "the state's second case of 2025" (press release, 2025-12-31,
  # https://www.ncdhhs.gov/news/press-releases/2025/12/31/child-presumed-positive-measles-north-carolina).
  # So: 2025 = 2 (final), 2026 = dashboard total - 1, and Polk County's 2026
  # count = its dashboard count - 1. This split holds only while the dashboard
  # shows that window and no newly reported cases; if the page changes, stop
  # rather than write a count that may span two years (the run then reports
  # "not updated: nc" and the last good data are kept).
  WINDOW_RE <- "(?i)cases\\s+of\\s+measles\\s+reported\\s+in\\s+\\d+\\s+NC\\s+counties\\s+during\\s+the\\s+increase\\s+in\\s+measles\\s+cases\\s+seen\\s+from\\s+December\\s+2025\\s+through\\s+February\\s+2026"
  NC_2025_FINAL <- 2
  DEC2025_IN_WINDOW <- c("37149" = 1)  # Polk County
  n_new <- as.numeric(str_match(txt, "(?i)(\\d+)\\s+Newly\\s+Reported\\s+Cases?")[, 2])
  if (!grepl(WINDOW_RE, txt, perl = TRUE) || is.na(n_new) || n_new > 0 || is.na(tot_val)) {
    stop("NC page no longer shows only the Dec 2025 - Feb 2026 case window with 0 newly reported cases ",
         "(newly reported: ", n_new, ", window total: ", tot_val, "). Check how to split the count by year before updating.")
  }

  state_df <- bind_rows(
    tibble(geography = "37", time = "2025-12-31", value = NC_2025_FINAL, source_update_date = src_date),
    tibble(geography = "37", time = src_date, value = as.numeric(tot_val) - sum(DEC2025_IN_WINDOW), source_update_date = src_date)
  )
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  if (!is.null(age_df) && nrow(age_df) > 0) {
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }

  if (file.exists(raw_csv_gz)) {
    nc_lk <- load_county_lookup("37")
    c_raw <- vroom::vroom(raw_csv_gz, show_col_types = FALSE)
    if (all(c("county", "title") %in% tolower(names(c_raw)))) {
      names(c_raw) <- tolower(names(c_raw))
      county_df <- c_raw %>%
        mutate(
          county_clean = clean_county_key(county),
          value = ifelse(
            grepl("no cases", title, ignore.case = TRUE),
            0,
            suppressWarnings(as.numeric(str_extract(title, "\\d+")))
          )
        ) %>%
        filter(!is.na(value)) %>%
        left_join(nc_lk, by = "county_clean") %>%
        filter(!is.na(geography)) %>%
        # 2026 only: take out the Dec 2025 case(s) included in the dashboard window
        mutate(value = value - coalesce(unname(DEC2025_IN_WINDOW[geography]), 0)) %>%
        transmute(geography = geography, time = src_date, value = value, source_update_date = src_date)
      vroom::vroom_write(append_snapshot(county_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
    }
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}

