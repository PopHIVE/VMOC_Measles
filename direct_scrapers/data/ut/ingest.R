# =============================================================================
# Utah Measles Data Ingestion
# Source: https://epi.utah.gov/measles-response/
# Agency: Utah Department of Health and Human Services (Utah DHHS)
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


url_main <- "https://epi.utah.gov/measles-response/"
url_dash <- "https://files.epi.utah.gov/Utah%20measles%20dashboard.html"
f_main <- "raw/ut_measles_response.html"
f_widgets <- "raw/ut_dashboard_widgets.json"

lm_hdr <- fetch_html_resilient(url_main, f_main)

# Fetch Quarto dashboard HTML to temp file and extract only text + lightweight htmlwidget JSONs
# so we don't store 20MB of base64 fonts/map tiles in raw/
tmp_dash <- tempfile(fileext = ".html")
fetch_html_resilient(url_dash, tmp_dash)
dash_raw <- readChar(tmp_dash, file.info(tmp_dash)$size, useBytes = TRUE)
unlink(tmp_dash)

# Extract lightweight htmlwidget JSONs via fixed string splitting before libxml2 DOM parsing
# (avoids libxml2 10MB node cap after the 18MB Leaflet map widget)
raw_parts <- strsplit(dash_raw, "<script type=\"application/json\"", fixed = TRUE)[[1]][-1]
small_widgets <- list()
for (pt in raw_parts) {
  b_start <- regexpr(">", pt, fixed = TRUE)
  e_pos <- regexpr("</script>", pt, fixed = TRUE)
  if (b_start > 0 && e_pos > b_start && (e_pos - b_start) < 100000) {
    small_widgets[[length(small_widgets) + 1]] <- substr(pt, b_start + 1, e_pos - 1)
  }
}

# Strip base64 assets and large scripts before parsing HTML text
dash_clean <- gsub("data:[a-zA-Z0-9/+.-]+;base64,[A-Za-z0-9+/=]+", "BASE64", dash_raw, perl = TRUE)
doc_dash <- read_html(dash_clean)
dash_txt <- html_text2(doc_dash)
jsonlite::write_json(list(dash_text = substr(dash_txt, 1, 5000), widgets = small_widgets), f_widgets, auto_unbox = TRUE, pretty = TRUE)

raw_state <- list(hash = unname(tools::md5sum(c(f_main, f_widgets))))

if (!identical(process$raw_state, raw_state)) {
  doc_main <- read_html(f_main, encoding = "UTF-8")
  txt_main <- html_text2(doc_main)

  m_rep <- str_match(dash_txt, "(?i)Report\\s+date:\\s*([A-Za-z]+\\s+\\d{1,2},\\s+202\\d)")[, 2]
  src_date <- if (!is.na(m_rep)) format(mdy(m_rep), "%Y-%m-%d") else extract_meta_or_hdr_date(doc_main, txt_main, lm_hdr)
  if (is.na(src_date)) src_date <- posting_date_fallback()

  # Annual counts from main page ("diagnosed in 2025: 197", "in 2026 to date: 528")
  v25 <- as.numeric(str_match(txt_main, "(?i)diagnosed\\s+in\\s+2025:\\s*(\\d+)")[, 2])
  v26 <- as.numeric(str_match(txt_main, "(?i)in\\s+2026\\s+to\\s+date:\\s*(\\d+)")[, 2])
  v_tot <- as.numeric(str_match(txt_main, "(?i)diagnosed\\s+with\\s+measles\\s+in\\s+this\\s+outbreak:\\s*(\\d+)")[, 2])

  state_rows <- list()
  if (!is.na(v25)) state_rows[[length(state_rows) + 1]] <- tibble(geography = "49", time = "2025-12-31", value = v25, source_update_date = src_date)
  if (!is.na(v26)) {
    state_rows[[length(state_rows) + 1]] <- tibble(geography = "49", time = src_date, value = v26, source_update_date = src_date)
  } else if (!is.na(v_tot)) {
    state_rows[[length(state_rows) + 1]] <- tibble(geography = "49", time = src_date, value = v_tot, source_update_date = src_date)
  }
  state_df <- bind_rows(state_rows)
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  # Map Utah 13 Local Health Departments to primary 5-digit county FIPS (PopHIVE convention)
  ut_lhd_fips <- c(
    "Bear River" = "49005",
    "Central Utah" = "49041",
    "Davis County" = "49011",
    "Salt Lake County" = "49035",
    "San Juan" = "49037",
    "Southeast Utah" = "49007",
    "Southwest Utah" = "49053",
    "Summit County" = "49043",
    "Tooele County" = "49045",
    "TriCounty" = "49047",
    "Utah County" = "49049",
    "Wasatch County" = "49051",
    "Weber-Morgan" = "49057"
  )

  age_df <- NULL
  county_df <- NULL

  for (w_str in small_widgets) {
    wj <- tryCatch(jsonlite::fromJSON(w_str, simplifyVector = FALSE), error = function(e) NULL)
    if (is.null(wj) || is.null(wj$x)) next

    # DT local health department table
    if (!is.null(wj$x$container) && grepl("Jurisdiction", wj$x$container) && length(wj$x$data) >= 2) {
      lhds <- unlist(wj$x$data[[1]])
      cnts <- as.numeric(unlist(wj$x$data[[2]]))
      county_df <- tibble(lhd = lhds, value = cnts) %>%
        mutate(geography = unname(ut_lhd_fips[lhd])) %>%
        filter(!is.na(geography), !is.na(value)) %>%
        transmute(geography = geography, time = src_date, value = value, source_update_date = src_date)
    }

    # Plotly Age Group chart
    if (grepl("<18 years|18\\+ years|Age Group", w_str, ignore.case = TRUE) && !is.null(wj$x$data) && is.null(wj$x$container)) {
      age_list <- lapply(wj$x$data, function(tr) {
        if (!is.list(tr) || is.null(tr$x) || is.null(tr$y)) return(NULL)
        tibble(age = as.character(unlist(tr$x)), value = as.numeric(unlist(tr$y)))
      })
      age_df <- bind_rows(age_list) %>%
        filter(!is.na(age), !is.na(value)) %>%
        group_by(age) %>%
        summarize(value = sum(value, na.rm = TRUE), .groups = "drop") %>%
        transmute(geography = "49", time = src_date, age = age, value = value, source_update_date = src_date)
    }
  }

  if (!is.null(age_df) && nrow(age_df) > 0) {
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }
  if (!is.null(county_df) && nrow(county_df) > 0) {
    vroom::vroom_write(append_snapshot(county_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}

