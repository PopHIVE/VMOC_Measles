library(dcf)

# Builds the direct scraper sources one at a time, so that a source that fails
# (scrape error, timeout, or a blocking dcf_check issue) does not stop the
# others from updating. The bundle, report, file log, and status diagram are
# then rebuilt from whatever source data is kept.

project_dir <- if (file.exists("settings.json")) "." else "direct_scrapers"

env_flag <- function(name) {
  tolower(Sys.getenv(name, unset = "false")) %in% c("true", "1", "yes")
}
target_source <- trimws(Sys.getenv("DCF_SOURCE", unset = ""))
force_flag <- env_flag("DCF_FORCE")
clear_flag <- env_flag("DCF_CLEAR_STATE")
# Put failed sources back to their last committed state (git checkout HEAD +
# git clean on their directories). This discards uncommitted changes there, so
# it is off unless enabled; the GitHub workflow turns it on.
restore_flag <- env_flag("DCF_RESTORE_FAILED")
# Seconds one source may run before it is stopped and counted as failed.
time_limit <- suppressWarnings(
  as.numeric(Sys.getenv("DCF_SOURCE_TIME_LIMIT", unset = "600"))
)
if (is.na(time_limit) || time_limit <= 0) time_limit <- 600

# dcf_check() codes that keep a source's new data from being used. Other codes
# (levels_changed, geography_dropped, not_compressed) come up in routine
# updates, e.g. when a snapshot's as-of date moves, so they are only reported.
# check_error is this script's own code for dcf_check() itself failing.
blocking_codes <- c(
  "cant_read",
  "geography_nas",
  "time_nas",
  "dropped_measure",
  "type_changed",
  "missing_info",
  "check_error"
)

data_subdir <- jsonlite::read_json(
  file.path(project_dir, "settings.json")
)$data_dir
data_dir <- file.path(project_dir, data_subdir)
process_files <- list.files(
  data_dir,
  "^process\\.json$",
  recursive = TRUE,
  full.names = TRUE
)
projects <- basename(dirname(process_files))
is_bundle <- vapply(
  process_files,
  function(f) identical(jsonlite::read_json(f)$type, "bundle"),
  TRUE
)
sources <- projects[!is_bundle]
bundles <- projects[is_bundle]

if (nzchar(target_source)) {
  if (!(target_source %in% projects)) {
    stop("DCF_SOURCE '", target_source, "' is not a project in ", data_dir)
  }
  sources <- intersect(sources, target_source)
  force_flag <- TRUE
}

# helpers ---------------------------------------------------------------------

package_file <- function(name) {
  file.path(
    data_dir,
    name,
    if (name %in% bundles) "dist" else "standard",
    "datapackage.json"
  )
}

file_md5 <- function(file) {
  if (file.exists(file)) unname(tools::md5sum(file)) else NA_character_
}

# column types as recorded in a project's datapackage, keyed "file|column"
field_types <- function(name) {
  types <- list()
  if (file.exists(package_file(name))) {
    for (resource in jsonlite::read_json(package_file(name))$resources) {
      for (field in resource$schema$fields) {
        types[[paste0(resource$filename, "|", field$name)]] <- field$type
      }
    }
  }
  types
}

script_failures <- function(name) {
  process <- jsonlite::read_json(file.path(data_dir, name, "process.json"))
  failed <- Filter(function(s) isFALSE(s$last_status$success), process$scripts)
  vapply(
    failed,
    function(s) {
      log <- paste(unlist(s$last_status$log), collapse = " ")
      paste0(s$path, " failed: ", substr(log, 1L, 300L))
    },
    ""
  )
}

check_project <- function(name) {
  tryCatch(
    dcf_check(name, project_dir = project_dir)[[name]],
    error = function(e) {
      list(dcf_check = list(data = paste("check_error:", conditionMessage(e))))
    }
  )
}

classify_issues <- function(issues, previous_types) {
  blocking <- warnings <- character()
  for (file in names(issues)) {
    for (code in unlist(issues[[file]], use.names = FALSE)) {
      entry <- paste0(basename(file), ": ", code)
      kind <- sub(":.*$", "", code)
      column <- trimws(sub("^[^:]*:?", "", code))
      # a column that was entirely missing (type "unknown") now having values
      # is not a real type change
      from_unknown <- kind == "type_changed" &&
        identical(
          previous_types[[paste0(basename(file), "|", column)]],
          "unknown"
        )
      if (kind %in% blocking_codes && !from_unknown) {
        blocking <- c(blocking, entry)
      } else {
        warnings <- c(warnings, entry)
      }
    }
  }
  list(blocking = blocking, warnings = warnings)
}

# dcf_check reads geography and time as text, so its geography_nas / time_nas
# checks miss blank or "NA" values in CSVs. Check the ID formats these sources
# use directly: FIPS geography (2, 5, or 7 digits) and ISO dates.
id_issues <- function(name) {
  issues <- character()
  files <- list.files(
    file.path(data_dir, name, "standard"),
    "\\.csv(\\.gz)?$",
    full.names = TRUE
  )
  for (file in files) {
    data <- tryCatch(
      vroom::vroom(
        file,
        col_types = vroom::cols(.default = "c"),
        na = character(),
        show_col_types = FALSE,
        progress = FALSE
      ),
      error = function(e) NULL
    )
    # an unreadable file is reported by dcf_check as cant_read
    if (is.null(data)) next
    if (
      "geography" %in% names(data) &&
        !all(grepl("^(\\d{2}|\\d{5}|\\d{7})$", data$geography))
    ) {
      issues <- c(issues, paste0(basename(file), ": invalid_geography"))
    }
    if (
      "time" %in% names(data) &&
        !all(grepl("^\\d{4}-\\d{2}-\\d{2}$", data$time))
    ) {
      issues <- c(issues, paste0(basename(file), ": invalid_time"))
    }
  }
  issues
}

# Issues come from the change report in the project's datapackage, which is
# only rewritten when its data change; if it was not rewritten in this run,
# its report is from an earlier run and does not describe this run's update.
review_project <- function(name, failures) {
  issues <- check_project(name)
  found <- list(blocking = character(), warnings = character())
  if (!identical(previous_md5[[name]], file_md5(package_file(name)))) {
    found <- classify_issues(issues, previous_types[[name]])
    if (!(name %in% bundles)) {
      found$blocking <- c(found$blocking, id_issues(name))
    }
  }
  results[[name]] <<- list(
    failures = c(failures, found$blocking),
    warnings = found$warnings,
    issues = issues
  )
}

git <- function(...) {
  system2(
    "git",
    c("-C", shQuote(project_dir), ...),
    stdout = FALSE,
    stderr = FALSE
  )
}

restore <- function(paths) {
  for (path in paths) {
    if (git("checkout", "HEAD", "--", shQuote(path)) != 0L) {
      warning("could not restore ", path, " from HEAD", call. = FALSE)
    }
    git("clean", "-fdq", "--", shQuote(path))
  }
}

on_github <- nzchar(Sys.getenv("GITHUB_ACTIONS"))
annotate <- function(level, title, message) {
  if (on_github) {
    escape <- function(x) {
      gsub("\n", "%0A", gsub("\r", "%0D", gsub("%", "%25", x, fixed = TRUE)))
    }
    cat(sprintf("::%s title=%s::%s\n", level, escape(title), escape(message)))
  }
}
set_output <- function(name, value) {
  output_file <- Sys.getenv("GITHUB_OUTPUT")
  if (nzchar(output_file)) {
    cat(sprintf("%s=%s\n", name, value), file = output_file, append = TRUE)
  }
}

# sources ---------------------------------------------------------------------

names(projects) <- projects
previous_md5 <- lapply(projects, function(name) file_md5(package_file(name)))
previous_types <- lapply(projects, field_types)
results <- list()
timings <- list()
logs <- list()

for (name in sources) {
  error <- tryCatch(
    {
      setTimeLimit(elapsed = time_limit, transient = TRUE)
      run <- dcf_process(
        name,
        project_dir = project_dir,
        is_auto = TRUE,
        force = force_flag,
        clear_state = clear_flag
      )
      timings <- c(timings, run$timings)
      logs <- c(logs, run$logs)
      NULL
    },
    error = function(e) conditionMessage(e),
    finally = setTimeLimit(elapsed = Inf)
  )
  review_project(
    name,
    c(
      if (!is.null(error)) paste("processing failed:", error),
      script_failures(name)
    )
  )
}

failed_sources <- sources[vapply(
  sources,
  function(name) length(results[[name]]$failures) > 0L,
  TRUE
)]
if (length(failed_sources)) {
  if (restore_flag) {
    restore(file.path(data_subdir, failed_sources))
  } else {
    message(
      "DCF_RESTORE_FAILED is off, so the failed sources' new files are left ",
      "in place and will be included in the bundle"
    )
  }
}

# bundle, report, file log, and status diagram ---------------------------------

failed_bundles <- character()
if (length(bundles)) {
  # clear_state makes the bundle rebuild from the sources as they are now,
  # which also makes dcf_build regenerate the report
  error <- tryCatch(
    {
      dcf_build(
        project_dir,
        is_auto = TRUE,
        name = bundles,
        clear_state = TRUE,
        make_diagram = FALSE
      )
      NULL
    },
    error = function(e) conditionMessage(e)
  )
  for (name in bundles) {
    review_project(
      name,
      c(
        if (!is.null(error)) paste("build failed:", error),
        script_failures(name)
      )
    )
  }
  failed_bundles <- bundles[vapply(
    bundles,
    function(name) length(results[[name]]$failures) > 0L,
    TRUE
  )]
  if (length(failed_bundles)) {
    if (restore_flag) {
      restore(c(
        file.path(data_subdir, failed_bundles),
        "report.json.gz",
        "file_log.json",
        "status.md"
      ))
    }
  } else {
    # dcf_build only processed the bundles, so add the sources' timings and
    # logs to the report before drawing the status diagram from it. Failed
    # sources were restored, so their process.json reads as successful; mark
    # them failed in this run's report so the diagram flags them, with why.
    tryCatch(
      {
        report_file <- file.path(project_dir, "report.json.gz")
        report <- jsonlite::read_json(report_file)
        report$source_times <- utils::modifyList(
          as.list(report$source_times),
          timings
        )
        report$logs <- utils::modifyList(as.list(report$logs), logs)
        for (name in failed_sources) {
          failures <- as.list(paste("Not updated:", results[[name]]$failures))
          report$issues[[name]] <- results[[name]]$issues
          report$logs[[name]] <- failures
          for (i in seq_along(report$processes[[name]]$scripts)) {
            report$processes[[name]]$scripts[[i]]$last_status <- list(
              log = failures,
              success = FALSE
            )
          }
        }
        jsonlite::write_json(
          report,
          gzfile(report_file),
          auto_unbox = TRUE,
          dataframe = "columns"
        )
        dcf_status_diagram(project_dir)
      },
      error = function(e) {
        warning(
          "could not update the report or status diagram: ",
          conditionMessage(e),
          call. = FALSE
        )
      }
    )
  }
}

# summary ---------------------------------------------------------------------

summary_lines <- c(
  "## Direct measles scrapers",
  "",
  sprintf(
    "%d of %d source(s) succeeded; %d failed%s.",
    length(sources) - length(failed_sources),
    length(sources),
    length(failed_sources),
    if (length(failed_sources)) {
      if (restore_flag) {
        " and were left at their last committed data"
      } else {
        " (their new files were left in place)"
      }
    } else {
      ""
    }
  ),
  if (length(bundles)) {
    if (length(failed_bundles)) {
      sprintf(
        "Bundle(s) **not** rebuilt: %s.",
        paste(failed_bundles, collapse = ", ")
      )
    } else {
      sprintf("Bundle(s) rebuilt: %s.", paste(bundles, collapse = ", "))
    }
  }
)
failed_projects <- c(failed_sources, failed_bundles)
if (length(failed_projects)) {
  summary_lines <- c(
    summary_lines,
    "",
    "| Project | Problem |",
    "| --- | --- |",
    vapply(
      failed_projects,
      function(name) {
        sprintf(
          "| %s | %s |",
          name,
          gsub(
            "|",
            "\\|",
            paste(results[[name]]$failures, collapse = "<br>"),
            fixed = TRUE
          )
        )
      },
      ""
    )
  )
}
warned_projects <- names(Filter(function(r) length(r$warnings), results))
if (length(warned_projects)) {
  summary_lines <- c(
    summary_lines,
    "",
    "<details><summary>Non-blocking dcf_check notes</summary>",
    "",
    vapply(
      warned_projects,
      function(name) {
        paste0("- **", name, "**: ", paste(results[[name]]$warnings, collapse = "; "))
      },
      ""
    ),
    "",
    "</details>"
  )
}

cat("", summary_lines, "", sep = "\n")
summary_file <- Sys.getenv("GITHUB_STEP_SUMMARY")
if (nzchar(summary_file)) {
  cat(summary_lines, sep = "\n", file = summary_file, append = TRUE)
}
for (name in failed_sources) {
  annotate(
    "warning",
    paste("Source", name, "not updated"),
    paste(results[[name]]$failures, collapse = "\n")
  )
}
for (name in failed_bundles) {
  annotate(
    "error",
    paste("Bundle", name, "not rebuilt"),
    paste(results[[name]]$failures, collapse = "\n")
  )
}
set_output("failed_sources", paste(failed_sources, collapse = ","))
set_output("bundle_failed", if (length(failed_bundles)) "true" else "false")
