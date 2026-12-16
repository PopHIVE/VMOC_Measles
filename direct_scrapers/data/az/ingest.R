# =============================================================================
# Arizona Measles Data Ingestion (Power BI Gov API)
# Source: https://www.azdhs.gov/preparedness/epidemiology-disease-control/measles/index.php
# Agency: Arizona Department of Health Services (AZDHS)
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

pbi_get_context <- function(cluster, rk) {
  url <- sprintf("https://%s/public/reports/%s/modelsAndExploration?preferReadOnlySession=true", cluster, rk)
  resp <- httr::GET(
    url,
    httr::add_headers(`X-PowerBI-ResourceKey` = rk, Accept = "application/json"),
    httr::user_agent("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"),
    httr::timeout(60)
  )
  httr::stop_for_status(resp)
  raw_txt <- httr::content(resp, "text", encoding = "UTF-8")
  j <- jsonlite::fromJSON(raw_txt, simplifyVector = FALSE)
  m_ref <- str_match(raw_txt, "\"LastRefreshTime\"\\s*:\\s*\"(\\d{4}-\\d{2}-\\d{2})")[, 2]
  list(
    model_id = as.integer(j$models[[1]]$id),
    dsid = as.character(j$models[[1]]$dbName),
    rid = as.character(j$exploration$report$objectId),
    last_refresh = m_ref
  )
}

pbi_query <- function(cluster, rk, ctx, entity, alias, group_cols, measure_col, agg_fn = 0L) {
  sel <- list()
  for (g in group_cols) {
    sel[[length(sel) + 1]] <- list(
      Column = list(Expression = list(SourceRef = list(Source = alias)), Property = g),
      Name = paste0(entity, ".", g)
    )
  }
  sel[[length(sel) + 1]] <- list(
    Aggregation = list(
      Expression = list(Column = list(Expression = list(SourceRef = list(Source = alias)), Property = measure_col)),
      Function = as.integer(agg_fn)
    ),
    Name = paste0("Agg(", entity, ".", measure_col, ")")
  )
  body <- list(
    version = "1.0.0",
    queries = list(list(
      Query = list(Commands = list(list(
        SemanticQueryDataShapeCommand = list(
          Query = list(
            Version = 2L,
            From = list(list(Name = alias, Entity = entity, Type = 0L)),
            Select = sel
          ),
          Binding = list(
            Primary = list(Groupings = list(list(Projections = as.list(seq_along(sel) - 1L)))),
            DataReduction = list(DataVolume = 4L, Primary = list(Window = list(Count = 2000L))),
            Version = 1L
          ),
          ExecutionMetricsKind = 1L
        )
      ))),
      QueryId = "",
      ApplicationContext = list(DatasetId = ctx$dsid, Sources = list(list(ReportId = ctx$rid, VisualId = "")))
    )),
    cancelQueries = list(),
    modelId = ctx$model_id
  )
  resp <- httr::POST(
    sprintf("https://%s/public/reports/querydata?synchronous=true", cluster),
    httr::add_headers(`X-PowerBI-ResourceKey` = rk, `Content-Type` = "application/json"),
    body = jsonlite::toJSON(body, auto_unbox = TRUE),
    httr::timeout(60)
  )
  httr::stop_for_status(resp)
  httr::content(resp, "text", encoding = "UTF-8")
}

decode_pbi_dsr <- function(json_txt) {
  j <- jsonlite::fromJSON(json_txt, simplifyVector = FALSE)
  ds <- j$results[[1]]$result$data$dsr$DS[[1]]
  if (is.null(ds) || is.null(ds$PH) || length(ds$PH) == 0) return(tibble())
  dm <- ds$PH[[1]]$DM0
  if (is.null(dm) || length(dm) == 0) return(tibble())
  vdicts <- ds$ValueDicts %||% list()

  # Scalar single-measure response (no group columns)
  if (!is.null(dm[[1]]$M0) && is.null(dm[[1]]$C)) {
    return(tibble(M0 = as.character(dm[[1]]$M0)))
  }

  cur_S <- dm[[1]]$S
  ncols <- length(cur_S)
  prev <- vector("list", ncols)
  rows <- list()

  for (r in dm) {
    if (!is.null(r$S)) {
      cur_S <- r$S
      ncols <- length(cur_S)
    }
    c_vals <- r$C %||% list()
    r_mask <- as.integer(r$R %||% 0L)
    null_mask <- as.integer(r[["\u00d8"]] %||% 0L)
    cur <- vector("list", ncols)
    ci <- 1L
    for (k in seq_len(ncols)) {
      bit <- bitwShiftL(1L, k - 1L)
      if (bitwAnd(null_mask, bit) != 0L) {
        cur[[k]] <- NA_character_
      } else if (bitwAnd(r_mask, bit) != 0L) {
        cur[[k]] <- prev[[k]]
      } else {
        v <- if (ci <= length(c_vals)) c_vals[[ci]] else NA
        ci <- ci + 1L
        dn <- cur_S[[k]]$DN
        if (!is.null(dn) && !is.null(vdicts[[dn]]) && is.numeric(v)) {
          v <- vdicts[[dn]][[as.integer(v) + 1L]]
        }
        cur[[k]] <- if (is.null(v) || is.na(v)) NA_character_ else as.character(v)
      }
      prev[[k]] <- cur[[k]]
    }
    names(cur) <- sapply(cur_S, `[[`, "N")
    rows[[length(rows) + 1]] <- as_tibble(cur)
  }
  bind_rows(rows)
}

parse_pbi_epoch_date <- function(x) {
  val <- suppressWarnings(as.numeric(x))
  if (!is.na(val) && val > 1e11) {
    return(format(as.POSIXct(val / 1000, origin = "1970-01-01", tz = "UTC"), "%Y-%m-%d"))
  }
  d <- tryCatch(as.Date(substr(as.character(x), 1, 10)), error = function(e) as.Date(NA))
  if (is.na(d)) d <- suppressWarnings(lubridate::mdy(as.character(x)))
  if (!is.na(d)) return(format(d, "%Y-%m-%d"))
  NA_character_
}


cluster <- "wabi-us-gov-iowa-api.analysis.usgovcloudapi.net"
rk <- "7e3484cb-6d33-4be3-b1ac-5c2d363191a6"
ctx <- pbi_get_context(cluster, rk)

q_kpis <- pbi_query(cluster, rk, ctx, "Pub1ic VPD_MeaslesKPIs", "k", c("KPIs"), "Cases", 0L)
q_ob <- pbi_query(cluster, rk, ctx, "Pub1ic VPD_MeaslesOB_data", "o", c("MMMYYYY"), "Cases", 0L)

f_raw <- "raw/az_powerbi.json"
jsonlite::write_json(
  list(last_refresh = ctx$last_refresh, kpis = jsonlite::fromJSON(q_kpis, simplifyVector = FALSE), ob = jsonlite::fromJSON(q_ob, simplifyVector = FALSE)),
  f_raw, auto_unbox = TRUE
)

raw_state <- list(hash = unname(tools::md5sum(f_raw)))

if (!identical(process$raw_state, raw_state)) {
  src_date <- if (!is.na(ctx$last_refresh) && nzchar(ctx$last_refresh)) ctx$last_refresh else posting_date_fallback()
  kpis_df <- decode_pbi_dsr(q_kpis)

  tot_row <- kpis_df %>% filter(grepl("total\\s+cases", G0, ignore.case = TRUE))
  tot_val <- suppressWarnings(as.numeric(tot_row$M0[1]))

  # "Total Cases" is the cumulative outbreak count since June 2025 (spans 2025-2026).
  # Split it by calendar year with the monthly outbreak series (MMMYYYY) so that
  # time = YYYY-12-31 is a completed-year total and time = refresh date is current-year
  # YTD. Only split when the monthly series adds up to the KPI total; otherwise keep
  # the cumulative value (documented in measure_info.json). Month is AZDHS's outbreak
  # month, so year totals can differ by a few cases from CDC/VMoC MMWR-year counts.
  state_df <- tibble(geography = "04", time = src_date, value = tot_val, source_update_date = src_date)
  ob_df <- tryCatch(decode_pbi_dsr(q_ob), error = function(e) tibble())
  if (nrow(ob_df) > 0 && all(c("G0", "M0") %in% names(ob_df)) && !is.na(tot_val)) {
    ob_df <- ob_df %>%
      mutate(
        yr = suppressWarnings(as.integer(str_extract(G0, "\\d{4}$"))),
        n = suppressWarnings(as.numeric(M0))
      ) %>%
      filter(!is.na(yr))
    ob_df$n[is.na(ob_df$n)] <- 0
    if (nrow(ob_df) > 0 && sum(ob_df$n) == tot_val) {
      cur_yr <- lubridate::year(as.Date(src_date))
      by_yr <- ob_df %>% group_by(yr) %>% summarize(value = sum(n), .groups = "drop")
      state_df <- bind_rows(
        by_yr %>% filter(yr < cur_yr) %>%
          transmute(geography = "04", time = paste0(yr, "-12-31"), value, source_update_date = src_date),
        tibble(geography = "04", time = src_date,
               value = sum(by_yr$value[by_yr$yr == cur_yr]), source_update_date = src_date)
      )
    }
  }
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  u18_row <- kpis_df %>% filter(grepl("under\\s*18", G0, ignore.case = TRUE))
  u18_pct <- suppressWarnings(as.numeric(u18_row$M0[1]))
  if (!is.na(tot_val) && !is.na(u18_pct)) {
    prop_u18 <- if (u18_pct > 1.5) u18_pct / 100 else u18_pct
    n_u18 <- round(tot_val * prop_u18)
    n_o18 <- max(0, tot_val - n_u18)
    age_df <- tibble(
      geography = "04",
      time = src_date,
      age = c("<18 years", "18+ years"),
      value = c(n_u18, n_o18),
      source_update_date = src_date
    )
    vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
