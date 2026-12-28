# =============================================================================
# New York City Measles Data Ingestion
# Source: https://www.nyc.gov/site/doh/health/health-topics/measles.page
# Agency: New York City Department of Health and Mental Hygiene (NYC DOHMH)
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


url <- "https://www.nyc.gov/site/doh/health/health-topics/measles.page"
raw_html <- "raw/nyc_measles.html"
lm_hdr <- fetch_html_resilient(url, raw_html)

doc <- read_html(raw_html, encoding = "UTF-8")
ifr <- html_attr(html_elements(doc, "iframe"), "src")
dw_src <- ifr[!is.na(ifr) & grepl("datawrapper\\.dwcdn\\.net", ifr)][1]
raw_csv_gz <- "raw/nyc_boroughs.csv.gz"
if (!is.na(dw_src)) {
  dw_csv_url <- paste0(sub("/+$", "", dw_src), "/dataset.csv")
  tmp_csv <- tempfile(fileext = ".csv")
  fetch_html_resilient(dw_csv_url, tmp_csv)
  if (file.exists(tmp_csv) && file.info(tmp_csv)$size > 20) {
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

  # "As of December 11, there have been eight confirmed measles cases in NYC in 2026..."
  m_asof <- str_match(txt, "(?i)As\\s+of\\s+([A-Za-z]+\\s+\\d{1,2})(?:,\\s*(202\\d))?[^.]{0,80}?(202\\d)")
  src_date <- if (!is.na(m_asof[1, 2])) {
    yr <- if (!is.na(m_asof[1, 3]) && m_asof[1, 3] != "") m_asof[1, 3] else m_asof[1, 4]
    format(mdy(paste(m_asof[1, 2], yr)), "%Y-%m-%d")
  } else extract_meta_or_hdr_date(doc, txt, lm_hdr)
  if (is.na(src_date)) src_date <- posting_date_fallback()

  word_nums <- c("zero"=0,"one"=1,"two"=2,"three"=3,"four"=4,"five"=5,"six"=6,"seven"=7,"eight"=8,"nine"=9,"ten"=10,
                 "eleven"=11,"twelve"=12,"thirteen"=13,"fourteen"=14,"fifteen"=15,"sixteen"=16,"seventeen"=17,"eighteen"=18,"nineteen"=19,"twenty"=20)
  parse_wn <- function(x) {
    x <- tolower(str_trim(x))
    if (x %in% names(word_nums)) unname(word_nums[x]) else suppressWarnings(as.numeric(x))
  }

  m_tot <- str_match(tolower(txt), "there\\s+have\\s+been\\s+([a-z]+|\\d+)\\s+confirmed\\s+measles\\s+cases?\\s+in\\s+nyc")[, 2]
  tot_val <- if (!is.na(m_tot)) parse_wn(m_tot) else NA_real_

  # Borough CSV from Datawrapper
  county_df <- NULL
  if (file.exists(raw_csv_gz)) {
    dw_df <- vroom::vroom(raw_csv_gz, show_col_types = FALSE)
    borough_fips <- c("Bronx"="36005", "Brooklyn"="36047", "Manhattan"="36061", "Queens"="36081", "Staten Island"="36085")
    b_cols <- intersect(names(dw_df), names(borough_fips))
    if (length(b_cols) > 0) {
      sums <- sapply(b_cols, function(col) sum(as.numeric(dw_df[[col]]), na.rm = TRUE))
      county_df <- tibble(
        geography = unname(borough_fips[b_cols]),
        time = src_date,
        value = as.numeric(sums),
        source_update_date = src_date
      )
      if (is.na(tot_val)) tot_val <- sum(county_df$value, na.rm = TRUE)
    }
  }

  # NYC citywide uses Census place FIPS 3651000
  state_df <- tibble(geography = "3651000", time = src_date, value = as.numeric(tot_val), source_update_date = src_date)
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  # Age breakdown ("five cases among children (up to age 18) and three cases among adults (age 19 and older)")
  m_ch <- str_match(tolower(txt), "([a-z]+|\\d+)\\s+cases?\\s+among\\s+children")[, 2]
  m_ad <- str_match(tolower(txt), "([a-z]+|\\d+)\\s+cases?\\s+among\\s+adults")[, 2]
  if (!is.na(m_ch) && !is.na(m_ad)) {
    age_df <- tibble(
      geography = "3651000",
      time = src_date,
      age = c("0-18 years", "19+ years"),
      value = as.numeric(c(parse_wn(m_ch), parse_wn(m_ad))),
      source_update_date = src_date
    )
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }

  if (!is.null(county_df) && nrow(county_df) > 0) {
    vroom::vroom_write(append_snapshot(county_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}

