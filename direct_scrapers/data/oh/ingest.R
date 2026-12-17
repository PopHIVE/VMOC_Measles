# =============================================================================
# Ohio Measles Data Ingestion (ODH Tableau Server VizQL + Categorical Filter)
# Source: https://data.ohio.gov/wps/portal/gov/data/view/summary-of-infectious-diseases-in-ohio?visualize=true
# Agency: Ohio Department of Health (ODH)
# =============================================================================

library(dplyr)
library(stringr)
library(lubridate)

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

fetch_tableau_bootstrap <- function(host, site, wb, view, cj = NULL) {
  own_cj <- is.null(cj)
  if (own_cj) {
    cj <- tempfile(fileext = ".cookies")
    on.exit(unlink(cj), add = TRUE)
  }
  ua_str <- "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
  vpre <- sprintf("%s/vizql%s/w/%s/v/%s", host, site, wb, view)

  r1 <- httr2::request(paste0(vpre, "/startSession/viewing?:embed=y&:showVizHome=no")) %>%
    httr2::req_method("POST") %>%
    httr2::req_user_agent(ua_str) %>%
    httr2::req_cookie_preserve(cj) %>%
    httr2::req_timeout(60) %>%
    httr2::req_perform()

  sid <- httr2::resp_header(r1, "x-session-id")
  gsh <- httr2::resp_header(r1, "global-session-header")
  hdr_dt <- httr2::resp_header(r1, "last-modified") %||% httr2::resp_header(r1, "date")

  req2 <- httr2::request(paste0(vpre, "/bootstrapSession/sessions/", sid)) %>%
    httr2::req_method("POST") %>%
    httr2::req_user_agent(ua_str) %>%
    httr2::req_cookie_preserve(cj) %>%
    httr2::req_body_form(sheet_id = view) %>%
    httr2::req_timeout(90)

  if (!is.null(gsh) && !is.na(gsh) && nzchar(gsh)) {
    req2 <- req2 %>% httr2::req_headers(`global-session-header` = gsh)
  }
  r2 <- httr2::req_perform(req2)
  list(raw = httr2::resp_body_string(r2), sid = sid, cj = cj, vpre = vpre, gsh = gsh, hdr_date = hdr_dt)
}

parse_tableau_chunks <- function(raw_txt) {
  raw_trim <- sub("^\\s+", "", raw_txt)
  if (startsWith(raw_trim, "{")) {
    obj <- tryCatch(jsonlite::fromJSON(raw_trim, simplifyVector = FALSE), error = function(e) NULL)
    return(if (is.null(obj)) list() else list(obj))
  }
  pos <- 1L
  n <- nchar(raw_txt, type = "chars")
  objs <- list()
  while (pos <= n) {
    sub_head <- substr(raw_txt, pos, min(n, pos + 20L))
    semi <- regexpr(";", sub_head, fixed = TRUE)
    if (semi < 0) break
    chunk_len <- suppressWarnings(as.integer(substr(sub_head, 1L, semi - 1L)))
    if (is.na(chunk_len) || chunk_len <= 0) break
    j_start <- pos + semi
    j_str <- substr(raw_txt, j_start, j_start + chunk_len - 1L)
    obj <- tryCatch(jsonlite::fromJSON(j_str, simplifyVector = FALSE), error = function(e) NULL)
    if (!is.null(obj)) objs[[length(objs) + 1]] <- obj
    pos <- j_start + chunk_len
  }
  objs
}

extract_tableau_worksheets <- function(objs, extra_objs = list()) {
  seg_map <- list()
  collect_segs <- function(x) {
    if (!is.list(x)) return()
    if (!is.null(x$dataSegments) && is.list(x$dataSegments)) {
      for (sn in names(x$dataSegments)) {
        seg_map[[sn]] <<- x$dataSegments[[sn]]$dataColumns
      }
      return()
    }
    for (el in x) if (is.list(el)) collect_segs(el)
  }
  collect_segs(objs)
  if (length(extra_objs) > 0) collect_segs(extra_objs)

  dict <- list()
  snames <- names(seg_map)
  ord <- order(suppressWarnings(as.integer(snames)))
  for (sn in snames[ord]) {
    dcols <- seg_map[[sn]]
    if (is.list(dcols)) {
      for (col in dcols) {
        dt <- col$dataType
        if (is.null(dt) || identical(dt, "spatial")) next
        vals <- unlist(lapply(col$dataValues, function(v) if (is.null(v)) NA_character_ else as.character(v)))
        dict[[dt]] <- c(dict[[dt]], vals)
      }
    }
  }

  ws_tables <- list()
  decode_pcols <- function(ws_name, pcols) {
    if (is.null(pcols$vizDataColumns) || is.null(pcols$paneColumnsList)) return()
    vcols <- pcols$vizDataColumns
    for (pi in seq_along(pcols$paneColumnsList)) {
      pcl <- pcols$paneColumnsList[[pi]]$vizPaneColumns
      col_list <- list()
      max_len <- 0L
      for (vc in vcols) {
        fn <- vc$fieldCaption %||% vc$fn %||% ""
        ci <- vc$columnIndices
        dt <- vc$dataType %||% ""
        if (!nzchar(fn) || length(ci) == 0 || identical(dt, "spatial")) next
        idx1 <- ci[[1]] + 1L
        if (idx1 > length(pcl)) next
        pane_col <- pcl[[idx1]]
        alias_idx <- unlist(pane_col$aliasIndices)
        val_idx <- unlist(pane_col$valueIndices)
        use_idx <- if (length(alias_idx) > 0) alias_idx else val_idx
        if (length(use_idx) == 0) next
        pool <- dict[[dt]]
        cstr_pool <- dict[["cstring"]]
        resolved <- sapply(use_idx, function(ix) {
          if (is.na(ix)) return(NA_character_)
          if (ix < 0) {
            cix <- (-ix)
            if (!is.null(cstr_pool) && cix >= 1L && cix <= length(cstr_pool)) return(cstr_pool[[cix]])
            return(NA_character_)
          }
          rix <- ix + 1L
          if (!is.null(pool) && rix >= 1L && rix <= length(pool)) pool[[rix]] else as.character(ix)
        })
        col_list[[fn]] <- unname(resolved)
        if (length(resolved) > max_len) max_len <- length(resolved)
      }
      if (length(col_list) > 0 && max_len > 0) {
        ok_cols <- list()
        for (cn in names(col_list)) {
          v <- col_list[[cn]]
          if (length(v) == max_len) ok_cols[[cn]] <- v
          else if (length(v) == 1L) ok_cols[[cn]] <- rep(v, max_len)
        }
        if (length(ok_cols) > 0) {
          key <- if (pi == 1L) ws_name else paste0(ws_name, "__pane", pi)
          ws_tables[[key]] <<- as_tibble(ok_cols)
        }
      }
    }
  }

  walk_ws <- function(x) {
    if (!is.list(x)) return()
    if (!is.null(x$presModelMap$vizData$presModelHolder$genPresModelMapPresModel$presModelMap)) {
      pmm <- x$presModelMap$vizData$presModelHolder$genPresModelMapPresModel$presModelMap
      for (ws_name in names(pmm)) {
        decode_pcols(ws_name, pmm[[ws_name]]$presModelHolder$genVizDataPresModel$paneColumnsData)
      }
    }
    if (!is.null(x$zones) && is.list(x$zones)) {
      for (zn in names(x$zones)) {
        vis <- x$zones[[zn]]$presModelHolder$visual
        if (!is.null(vis$vizData$paneColumnsData)) {
          ws_nm <- vis$worksheet %||% paste0("zone_", zn)
          decode_pcols(ws_nm, vis$vizData$paneColumnsData)
        }
      }
    }
    for (el in x) if (is.list(el)) walk_ws(el)
  }

  target_objs <- if (length(extra_objs) > 0) extra_objs else objs
  walk_ws(target_objs)
  ws_tables
}

parse_any_date <- function(x) {
  if (is.null(x) || length(x) == 0 || is.na(x[1])) return(NA_character_)
  s <- str_trim(as.character(x[1]))
  d <- suppressWarnings(lubridate::mdy(s))
  if (is.na(d)) d <- tryCatch(as.Date(substr(s, 1, 10)), error = function(e) as.Date(NA))
  if (!is.na(d) && lubridate::year(d) >= 2024 && lubridate::year(d) <= 2027) return(format(d, "%Y-%m-%d"))
  NA_character_
}


tableau_command <- function(boot, cj, path, ...) {
  req <- httr2::request(paste0(boot$vpre, "/sessions/", boot$sid, "/commands/tabdoc/", path)) %>%
    httr2::req_method("POST") %>%
    httr2::req_user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36") %>%
    httr2::req_cookie_preserve(cj) %>%
    httr2::req_body_multipart(...) %>%
    httr2::req_timeout(90)
  if (!is.null(boot$gsh) && !is.na(boot$gsh) && nzchar(boot$gsh)) {
    req <- req %>% httr2::req_headers(`global-session-header` = boot$gsh)
  }
  httr2::resp_body_string(httr2::req_perform(req))
}

MEASLES_VALUES <- '["Measles - imported from outside Ohio","Measles - indigenous to Ohio","Measles - indigenous/imported Status Not Determined"]'

# The dashboard's "Event Start Date" ([Parameter 1]) defaults to one year before
# its "Event End Date" ([Parameter 2]), i.e. a trailing 365-day window. Each call
# opens a fresh session, filters to measles, sets the window and returns the
# total tile and the county map for it. Added 2026-12-17: a 1/1/2026 start gave
# 495 (= VMoC 2026) and 1/1-12/31/2025 gave 45 (= VMoC 2025), both with county
# maps summing to the total.
oh_window <- function(start, end = NULL) {
  cj <- tempfile(fileext = ".cookies")
  on.exit(unlink(cj), add = TRUE)
  boot <- fetch_tableau_bootstrap(
    "https://analytics.das.ohio.gov", "/t/ODHDPPUB",
    "GeneralCaseCountPublicPROD", "GeographicalDistribution", cj = cj
  )
  # Dynamically discover REPORTABLECONDITION field name if proxy ID ever rotates
  m_fn <- str_match(boot$raw, "\\[sqlproxy\\.[^\\]]+\\]\\.\\[none:REPORTABLECONDITION:nk\\]")[1, 1]
  g_field <- if (!is.na(m_fn) && nzchar(m_fn)) m_fn else "[sqlproxy.0ah47ck07dnblo1adilre19gt70y].[none:REPORTABLECONDITION:nk]"

  resp <- list(tableau_command(
    boot, cj, "categorical-filter",
    visualIdPresModel = '{"worksheet":"County Map","dashboard":"Geographical Distribution"}',
    globalFieldName = g_field,
    membershipTarget = "filter",
    filterValues = MEASLES_VALUES,
    filterUpdateType = "filter-replace"
  ))
  resp[[length(resp) + 1]] <- tableau_command(boot, cj, "set-parameter-value",
    globalFieldName = "[Parameters].[Parameter 1]", valueString = start, useUsLocale = "true")
  if (!is.null(end)) {
    resp[[length(resp) + 1]] <- tableau_command(boot, cj, "set-parameter-value",
      globalFieldName = "[Parameters].[Parameter 2]", valueString = end, useUsLocale = "true")
  }
  # Value dictionaries arrive spread over the responses: decode them together
  ws <- extract_tableau_worksheets(
    parse_tableau_chunks(boot$raw),
    unlist(lapply(resp, parse_tableau_chunks), recursive = FALSE)
  )

  tot_val <- NA_real_
  cty_src <- NULL
  for (wn in names(ws)) {
    wdf <- ws[[wn]]
    if (ncol(wdf) == 1 && nrow(wdf) == 1 && any(grepl("Case Count", names(wdf), ignore.case = TRUE))) {
      tot_val <- suppressWarnings(as.numeric(gsub(",", "", wdf[[1]][1])))
    }
    if (any(grepl("County", names(wdf), ignore.case = TRUE)) && any(grepl("Case Count", names(wdf), ignore.case = TRUE))) {
      if (is.null(cty_src) || nrow(wdf) > nrow(cty_src)) cty_src <- wdf
    }
  }
  list(raw = boot$raw, ws = ws, tot = tot_val, cty_src = cty_src)
}

county_rows <- function(cty_src, time_val, src_date) {
  if (is.null(cty_src)) return(NULL)
  ccol <- names(cty_src)[grepl("County", names(cty_src), ignore.case = TRUE)][1]
  vcol <- names(cty_src)[grepl("Case Count", names(cty_src), ignore.case = TRUE)][1]
  if (is.na(ccol) || is.na(vcol)) return(NULL)
  cty_src %>%
    mutate(
      county_clean = clean_county_key(.data[[ccol]]),
      val = suppressWarnings(as.numeric(gsub(",", "", .data[[vcol]])))
    ) %>%
    filter(!is.na(val), county_clean != "unknown") %>%
    inner_join(lk, by = "county_clean") %>%
    group_by(geography) %>%
    summarize(value = sum(val, na.rm = TRUE), .groups = "drop") %>%
    transmute(geography = geography, time = time_val, value = value, source_update_date = src_date)
}

# A snapshot replaces every row on file for the same date, so a county that
# drops out of the map does not keep an earlier value for that date
replace_snapshot <- function(new_df, path) {
  if (file.exists(path)) {
    old <- vroom::vroom(path, show_col_types = FALSE, col_types = vroom::cols(.default = "c"))
    # Unchanged rows stay so append_snapshot keeps their first retrieved_date
    stale <- old$time %in% unique(new_df$time) &
      !paste(old$geography, old$time) %in% paste(new_df$geography, new_df$time)
    old <- old[!stale, , drop = FALSE]
    vroom::vroom_write(old, path, delim = ",")
  }
  vroom::vroom_write(append_snapshot(new_df, path, c("geography", "time")), path, delim = ",")
}

lk <- load_county_lookup("39")

# Date of the latest data: the dashboard's end date (the latest date on the page)
cj0 <- tempfile(fileext = ".cookies")
first <- fetch_tableau_bootstrap(
  "https://analytics.das.ohio.gov", "/t/ODHDPPUB",
  "GeneralCaseCountPublicPROD", "GeographicalDistribution", cj = cj0
)
unlink(cj0)
m_dates <- str_extract_all(first$raw, "\\b\\d{1,2}/\\d{1,2}/202\\d\\b")[[1]]
parsed_dates <- suppressWarnings(lubridate::mdy(m_dates))
parsed_dates <- parsed_dates[!is.na(parsed_dates) & parsed_dates <= (Sys.Date() + 1)]
src_date <- if (length(parsed_dates) > 0) format(max(parsed_dates), "%Y-%m-%d") else posting_date_fallback()
cur_yr <- lubridate::year(as.Date(src_date))

ytd <- oh_window(sprintf("1/1/%d", cur_yr))
prev <- oh_window(sprintf("1/1/%d", cur_yr - 1), sprintf("12/31/%d", cur_yr - 1))

f_raw <- "raw/oh_tableau.json"
jsonlite::write_json(
  list(
    source_update_date = src_date,
    ytd = list(window = sprintf("1/1/%d - %s", cur_yr, src_date), worksheets = ytd$ws),
    prev_year = list(window = sprintf("1/1/%d - 12/31/%d", cur_yr - 1, cur_yr - 1), worksheets = prev$ws)
  ),
  f_raw, auto_unbox = TRUE, pretty = TRUE
)

raw_state <- list(hash = unname(tools::md5sum(f_raw)))

if (!identical(process$raw_state, raw_state)) {
  state_rows <- list()
  cty_rows <- list()
  for (w in list(
    list(res = prev, time = sprintf("%d-12-31", cur_yr - 1), label = as.character(cur_yr - 1)),
    list(res = ytd, time = src_date, label = sprintf("%d YTD", cur_yr))
  )) {
    cdf <- county_rows(w$res$cty_src, w$time, src_date)
    csum <- if (is.null(cdf)) NA_real_ else sum(cdf$value, na.rm = TRUE)
    if (is.na(w$res$tot) || is.na(csum) || csum != w$res$tot) {
      message(sprintf("OH %s: county map sums to %s vs total %s; rows not written", w$label, csum, w$res$tot))
      next
    }
    state_rows[[length(state_rows) + 1]] <- tibble(geography = "39", time = w$time, value = w$res$tot, source_update_date = src_date)
    cty_rows[[length(cty_rows) + 1]] <- cdf
  }

  if (length(state_rows) > 0) {
    replace_snapshot(bind_rows(state_rows), "standard/data_state.csv.gz")
    replace_snapshot(bind_rows(cty_rows), "standard/data_county.csv.gz")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
