# =============================================================================
# Nevada Measles Data Ingestion (Power BI Gov API)
# Source: https://nvose.org/data-statistics/
# Agency: Nevada Department of Health and Human Services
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
rk <- "af1c7695-9e5f-403c-a5b1-82354a0b65f7"
ctx <- pbi_get_context(cluster, rk)

q_dt <- pbi_query(cluster, rk, ctx, "Date Dashboard Refreshed", "r", character(), "Date Last Refreshed", 4L)

# Filter Page 1 and Page 2 directly in SemanticQuery Where clause to Measles / Rubeola
pbi_query_measles <- function(entity, group_cols, disease_vals) {
  sel <- lapply(group_cols, function(g) {
    list(Column = list(Expression = list(SourceRef = list(Source = "p")), Property = g), Name = paste0(entity, ".", g))
  })
  sel[[length(sel) + 1]] <- list(
    Aggregation = list(
      Expression = list(Column = list(Expression = list(SourceRef = list(Source = "p")), Property = "Count")),
      Function = 0L
    ),
    Name = "Sum(Count)"
  )
  val_literals <- lapply(disease_vals, function(dv) list(list(Literal = list(Value = paste0("'", dv, "'")))))
  body <- list(
    version = "1.0.0",
    queries = list(list(
      Query = list(Commands = list(list(
        SemanticQueryDataShapeCommand = list(
          Query = list(
            Version = 2L,
            From = list(list(Name = "p", Entity = entity, Type = 0L)),
            Select = sel,
            Where = list(list(
              Condition = list(`In` = list(
                Expressions = list(list(Column = list(Expression = list(SourceRef = list(Source = "p")), Property = "Disease"))),
                Values = val_literals
              ))
            ))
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

q_dis <- pbi_query(cluster, rk, ctx, "Page 1", "p", c("Disease"), "Count", 0L)
dis_df <- decode_pbi_dsr(q_dis)
measles_names <- unique(dis_df$G0[grepl("measles|rubeola", dis_df$G0, ignore.case = TRUE)])
if (length(measles_names) == 0) measles_names <- c("Measles (rubeola)", "Measles")

q_p1 <- pbi_query_measles("Page 1", c("Year", "County"), measles_names)
q_p2 <- pbi_query_measles("Page 2", c("Year", "Group", "Demographic"), measles_names)

f_raw <- "raw/nv_powerbi.json"
jsonlite::write_json(
  list(
    refresh = jsonlite::fromJSON(q_dt, simplifyVector = FALSE),
    diseases = measles_names,
    page1 = jsonlite::fromJSON(q_p1, simplifyVector = FALSE),
    page2 = jsonlite::fromJSON(q_p2, simplifyVector = FALSE)
  ),
  f_raw, auto_unbox = TRUE
)

raw_state <- list(hash = unname(tools::md5sum(f_raw)))

if (!identical(process$raw_state, raw_state)) {
  dt_df <- decode_pbi_dsr(q_dt)
  src_date <- if (nrow(dt_df) > 0) parse_pbi_epoch_date(dt_df$M0[1]) else NA_character_
  if (is.na(src_date)) src_date <- ctx$last_refresh %||% posting_date_fallback()
  cur_yr <- substr(src_date, 1, 4)

  lk <- load_county_lookup("32")
  p1_raw <- decode_pbi_dsr(q_p1) %>%
    mutate(yr = str_trim(G0), raw_cty = str_trim(G1), county_clean = clean_county_key(G1), val = suppressWarnings(as.numeric(M0))) %>%
    filter(grepl("^20\\d{2}$", yr), !is.na(val)) %>%
    mutate(time = ifelse(yr == cur_yr, src_date, paste0(yr, "-12-31")))

  # Separate statewide rows (if any) from county rows
  is_state_row <- grepl("^(nevada|statewide|state|total|all)$", p1_raw$county_clean)
  if (any(is_state_row)) {
    state_df <- p1_raw %>%
      filter(is_state_row) %>%
      group_by(time) %>%
      summarize(value = max(val, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = "32", time = time, value = value, source_update_date = src_date)
  } else {
    state_df <- p1_raw %>%
      group_by(time) %>%
      summarize(value = sum(val, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = "32", time = time, value = value, source_update_date = src_date)
  }
  vroom::vroom_write(append_snapshot(state_df, "standard/data_state.csv.gz", c("geography", "time")), "standard/data_state.csv.gz", delim = ",")

  cty_df <- p1_raw %>%
    filter(!is_state_row) %>%
    inner_join(lk, by = "county_clean") %>%
    group_by(geography, time) %>%
    summarize(value = sum(val, na.rm = TRUE), .groups = "drop") %>%
    transmute(geography = geography, time = time, value = value, source_update_date = src_date)
  if (nrow(cty_df) > 0) {
    vroom::vroom_write(append_snapshot(cty_df, "standard/data_county.csv.gz", c("geography", "time")), "standard/data_county.csv.gz", delim = ",")
  }

  p2_raw <- decode_pbi_dsr(q_p2)
  if (nrow(p2_raw) > 0) {
    age_df <- p2_raw %>%
      mutate(yr = str_trim(G0), grp = tolower(str_trim(G1)), age = str_trim(G2), val = suppressWarnings(as.numeric(M0))) %>%
      filter(grepl("^20\\d{2}$", yr), grepl("age", grp), !is.na(age), nzchar(age), !is.na(val)) %>%
      mutate(time = ifelse(yr == cur_yr, src_date, paste0(yr, "-12-31"))) %>%
      group_by(time, age) %>%
      summarize(value = sum(val, na.rm = TRUE), .groups = "drop") %>%
      transmute(geography = "32", time = time, age = age, value = value, source_update_date = src_date)
    if (nrow(age_df) > 0) {
      vroom::vroom_write(append_snapshot(age_df, "standard/data_age.csv.gz", c("geography", "time", "age")), "standard/data_age.csv.gz", delim = ",")
    }
  }

  process$raw_state <- raw_state
  dcf::dcf_process_record(updated = process)
}
