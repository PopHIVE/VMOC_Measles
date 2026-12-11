library(dcf)

project_dir <- if (file.exists("settings.json")) "." else "direct_scrapers"

target_source <- trimws(Sys.getenv("DCF_SOURCE", unset = ""))
force_flag <- tolower(Sys.getenv("DCF_FORCE", unset = "false")) %in% c("true", "1", "yes")
clear_flag <- tolower(Sys.getenv("DCF_CLEAR_STATE", unset = "false")) %in% c("true", "1", "yes")

if (nzchar(target_source)) {
  dcf_process(
    name = target_source,
    project_dir = project_dir,
    is_auto = TRUE,
    force = TRUE,
    clear_state = clear_flag
  )
  if (target_source != "bundle_measles") {
    dcf_process(
      name = "bundle_measles",
      project_dir = project_dir,
      is_auto = TRUE,
      force = TRUE
    )
  }
} else {
  dcf_build(
    project_dir = project_dir,
    is_auto = TRUE,
    force = force_flag,
    clear_state = clear_flag
  )
}

issues <- dcf_check(project_dir = project_dir)
n_issues <- sum(lengths(issues))
cat(sprintf("dcf check complete: %d schema/metadata issue(s)\n", n_issues))
if (n_issues > 0L) {
  stop(sprintf("dcf_check reported %d issue(s)", n_issues))
}
