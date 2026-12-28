# =============================================================================
# Texas Measles Data Ingestion
# Source: https://www.dshs.texas.gov/vaccine-preventable-diseases/vaccine-preventable-disease-conditions/measles-rubeola/measles-rubeola/measles-rubeola-data
# Agency: Texas Department of State Health Services (TX DSHS)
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


library(tidyr)

url <- "https://www.dshs.texas.gov/vaccine-preventable-diseases/vaccine-preventable-disease-conditions/measles-rubeola/measles-rubeola/measles-rubeola-data"
raw_html <- "raw/tx_measles.html"
lm_hdr <- fetch_html_resilient(url, raw_html)

doc <- read_html(raw_html, encoding = "UTF-8")
hrefs <- html_attr(html_elements(doc, "a"), "href")
pdf_25_rel <- hrefs[!is.na(hrefs) & grepl("2025-measles.*\\.pdf$", hrefs, ignore.case = TRUE)][1]
raw_pdf <- "raw/tx_2025_measles_report.pdf"
if (!is.na(pdf_25_rel)) {
  pdf_url <- if (grepl("^http", pdf_25_rel)) pdf_25_rel else paste0("https://www.dshs.texas.gov", pdf_25_rel)
  tryCatch(fetch_html_resilient(pdf_url, raw_pdf), error = function(e) NULL)
}

raw_files <- c(raw_html, if (file.exists(raw_pdf)) raw_pdf else NULL)
raw_state <- list(hash = unname(tools::md5sum(raw_files)))

if (!identical(process$raw_state, raw_state)) {
  txt <- html_text2(doc)
  m_asof <- str_match(txt, "(?i)2026\\s+Measles\\s+Data\\s+Report\\s+as\\s+of\\s+(\\d{1,2}/\\d{1,2}/202\\d)")[, 2]
  src_date <- if (!is.na(m_asof)) format(mdy(m_asof), "%Y-%m-%d") else extract_meta_or_hdr_date(doc, txt, lm_hdr)
  if (is.na(src_date)) src_date <- posting_date_fallback()

  tables <- html_table(doc, fill = TRUE)
  tx_lk <- load_county_lookup("48")

  state_rows <- list()
  age_rows <- list()
  county_rows <- list()

  for (tb in tables) {
    nms <- str_trim(names(tb))
    nms_low <- tolower(nms)

    # 1. 2026 Home County table
    if ("home county" %in% nms_low && "total" %in% nms_low) {
      tcol <- which(nms_low == "total")[1]
      tmp <- tibble(
        raw_c = str_trim(as.character(tb[[1]])),
        val = suppressWarnings(as.numeric(gsub("[^0-9.]", "", as.character(tb[[tcol]]))))
      ) %>% filter(!is.na(val))

      tot26 <- tmp %>% filter(tolower(raw_c) == "total")
      if (nrow(tot26) > 0) {
        state_rows[[length(state_rows) + 1]] <- tibble(geography = "48", time = src_date, value = tot26$val[1], source_update_date = src_date)
      }
      county_rows[[length(county_rows) + 1]] <- tmp %>%
        filter(tolower(raw_c) != "total") %>%
        mutate(county_clean = clean_county_key(raw_c)) %>%
        left_join(tx_lk, by = "county_clean") %>%
        filter(!is.na(geography)) %>%
        transmute(geography = geography, time = src_date, value = val, source_update_date = src_date)
    }

    # 2. 2000-2024 Annual State Totals table
    yr_cols <- nms[grepl("^20\\d{2}\\*?$", nms)]
    if (length(yr_cols) >= 15 && nrow(tb) == 1) {
      vals <- suppressWarnings(as.numeric(gsub("[^0-9.]", "", as.character(unlist(tb[1, yr_cols])))))
      yrs <- gsub("\\*", "", yr_cols)
      state_rows[[length(state_rows) + 1]] <- tibble(
        geography = "48",
        time = paste0(yrs, "-12-31"),
        value = vals,
        source_update_date = src_date
      ) %>% filter(!is.na(value))
    }

    # 3. 2006-2024 Age Group table
    if (grepl("^age group", nms_low[1]) && length(yr_cols) >= 10) {
      tb_long <- tb %>%
        mutate(age = str_trim(as.character(.[[1]]))) %>%
        filter(!grepl("total", age, ignore.case = TRUE), age != "") %>%
        select(age, all_of(yr_cols)) %>%
        mutate(across(all_of(yr_cols), ~ suppressWarnings(as.numeric(gsub("[^0-9.]", "", as.character(.)))))) %>%
        pivot_longer(cols = all_of(yr_cols), names_to = "yr", values_to = "value") %>%
        filter(!is.na(value)) %>%
        transmute(
          geography = "48",
          time = paste0(gsub("\\*", "", yr), "-12-31"),
          age = paste0(age, " years"),
          value = value,
          source_update_date = src_date
        )
      age_rows[[length(age_rows) + 1]] <- tb_long
    }

    # 4. 2006-2024 County table
    if (nms_low[1] == "county" && length(yr_cols) >= 10) {
      tb_long <- tb %>%
        mutate(raw_c = str_trim(as.character(.[[1]]))) %>%
        filter(!grepl("total", raw_c, ignore.case = TRUE), raw_c != "") %>%
        select(raw_c, all_of(yr_cols)) %>%
        mutate(across(all_of(yr_cols), ~ suppressWarnings(as.numeric(gsub("[^0-9.]", "", as.character(.)))))) %>%
        pivot_longer(cols = all_of(yr_cols), names_to = "yr", values_to = "value") %>%
        filter(!is.na(value)) %>%
        mutate(county_clean = clean_county_key(raw_c)) %>%
        left_join(tx_lk, by = "county_clean") %>%
        filter(!is.na(geography)) %>%
        transmute(
          geography = geography,
          time = paste0(gsub("\\*", "", yr), "-12-31"),
          value = value,
          source_update_date = src_date
        )
      county_rows[[length(county_rows) + 1]] <- tb_long
    }
  }

  # 5. Parse 2025 Texas Measles Data Report PDF (50 counties + 2025 total = 803)
  if (file.exists(raw_pdf)) {
    pdf_lines <- unlist(strsplit(paste(pdftools::pdf_text(raw_pdf), collapse = "\n"), "\n"))
    c25_list <- list()
    tot_2025 <- NA_real_
    for (ln in pdf_lines) {
      ln_trim <- str_trim(ln)
      if (grepl("^Grand\\s+Total", ln_trim, ignore.case = TRUE)) {
        nums <- as.numeric(str_match_all(ln_trim, "(\\d+)\\s*\\(")[[1]][, 2])
        if (length(nums) > 0) tot_2025 <- sum(nums, na.rm = TRUE)
      } else {
        m_cty <- str_match(ln_trim, "^([A-Za-z ]+?)\\s{2,}(.+)$")
        if (!is.na(m_cty[1, 2])) {
          cname <- clean_county_key(m_cty[1, 2])
          if (cname %in% tx_lk$county_clean) {
            nums <- as.numeric(str_match_all(m_cty[1, 3], "(\\d+)\\s*\\(")[[1]][, 2])
            if (length(nums) > 0) {
              fips_code <- tx_lk$geography[match(cname, tx_lk$county_clean)]
              c25_list[[length(c25_list) + 1]] <- tibble(
                geography = fips_code,
                time = "2025-12-31",
                value = sum(nums, na.rm = TRUE),
                source_update_date = src_date
              )
            }
          }
        }
      }
    }
    if (!is.na(tot_2025)) {
      state_rows[[length(state_rows) + 1]] <- tibble(geography = "48", time = "2025-12-31", value = tot_2025, source_update_date = src_date)
    }
    if (length(c25_list) > 0) {
      county_rows[[length(county_rows) + 1]] <- bind_rows(c25_list)
    }
  }

  state_df <- bind_rows(state_rows) %>% distinct(geography, time, .keep_all = TRUE)
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  if (length(age_rows) > 0) {
    age_df <- bind_rows(age_rows) %>% distinct(geography, time, age, .keep_all = TRUE)
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }

  if (length(county_rows) > 0) {
    county_df <- bind_rows(county_rows) %>% distinct(geography, time, .keep_all = TRUE)
    vroom::vroom_write(append_snapshot(county_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}

