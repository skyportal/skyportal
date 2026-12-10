# Microlensing workflows

Open **Sources → Annotation columns** to combine filters on source fields and
group-visible annotations. Choose which columns to display, save column
presets, or export the matching rows as CSV. **Plot filtered sources** opens
the same filters under **Source Statistics → Annotation plots**, where you
can choose axes, colors, and error bars. Share either URL to share its settings.

Microlensing columns use the first available value from BAGLE, OGLE, MOA,
KMTNet, PRIME, or PUZLE. Select Roman membership and OGLE origin as filters to
reproduce the MNTLEAF view.

The source page has an **Astrometry** panel for a live Gaia DR3 counterpart,
including separation, astrometric uncertainties, and the number of candidates
in the search cone. The lookup uses the configured Gaia radius and magnitude
limit. The DR3 API remains available at both
`/api/sources/<id>/gaia_astrometry` and
`/api/sources/<id>/gaia_dr3_identifier`.

## Observation logs

Use **Observation Log** on a saved source to record achieved exposure, seeing,
status, reduction details, and notes. The compact view and full-screen view
share the same data, and the full record is available as CSV. Existing
`MNTLEAF_OBSERVATION_LOG` annotations retain their data and group visibility.
Creating a log requires the Annotate permission and an accessible active
source group. Authors and users who share an active saved group with the
log can edit it if they have the Annotate permission.

The API supports GET, POST, and PATCH at
`/api/sources/<id>/observation_log` and PUT and DELETE on individual rows
at `/api/sources/<id>/observation_log/<row-id>`.

To compare a historical Quality Details export to the current log, set
`SKYPORTAL_TOKEN` and run

```bash
uv run python tools/import_observation_log.py OB190017 \
  --host https://skyportal.example.org --input "Quality Details.csv" --dry-run
```

The importer writes a local review CSV. Remove `--dry-run` to create missing
rows. Use `--update-existing` to replace rows whose field values differ.

## Survey data and literature

`tools/import_microlensing.py` imports OGLE, MOA, KMTNet, and PRIME alert
lists, individual source fit annotations, and photometric series using
SkyPortal's normal APIs. Run from the repository root using a token with
access to the destination groups. Use an existing instrument ID and a
registered bandpass for photometry. Supply a separate `--site-instrument`
mapping for each KMTNet site when the instruments differ. Use `--filter-map`
to translate a survey band to the corresponding registered bandpass. Series
retain the source survey's reported magnitudes.

```bash
uv run python -m tools.import_microlensing \
  --host https://skyportal.example.org --survey OGLE --group 42 --dry-run alerts 2026
uv run python -m tools.import_microlensing \
  --host https://skyportal.example.org --survey OGLE --group 42 --dry-run \
  photometry OB260001 --instrument 11 --filter standard::i --exposure 60
uv run python -m tools.import_microlensing \
  --host https://skyportal.example.org --survey OGLE --group 42 --dry-run \
  annotation OB260001
```

The `footprint` command uses the supplied source coordinates to annotate
Roman GBTDS, Roman GPS, or Euclid GBS membership. For GBTDS detector polygons,
run the command in an environment that includes `pysiaf`.

```bash
uv run python -m tools.import_microlensing \
  --host https://skyportal.example.org --group 42 --dry-run \
  footprint OB260001 --coverage gps euclid
```

The `literature` command searches ADS for the source's compact and survey
designations and stored aliases. Set `ADS_API_KEY` to enable the lookup.
The command prints Markdown. Pass `--post-comment` to write it to the source.

The `bagle` command sends best-fit parameters and PNG plots to an existing
upload-only analysis service. `--plot-list` accepts a text file with one path
per line. Relative paths are resolved beside that file.

```bash
uv run python -m tools.import_microlensing \
  --host https://skyportal.example.org --group 42 --dry-run \
  bagle OB260001 --service 7 --model pspl_par --results results.json --plot-list plots.txt
```

BAGLE and PopClass fitting run in their analysis environments and send products
through the [upload-only analysis API](analysis.md). Joint photometry and
astrometry use the [photometric series API](photometric_series.md).

## Dashboard widgets

Enable `NasaApodWidget`, `RomanTwitterFeed`, or `RomanLaunchCountdown` by
setting its `show` field under `app.homepage_widgets` in your deployment
configuration. Set `launchDate` under the countdown widget's `props` to
an ISO 8601 timestamp with a timezone. The mission updates widget accepts
curated `posts` under `props`.

## Switching a MNTLEAF deployment to base SkyPortal

Use the base application entry point and the base frontend. If your deployment
overrides the route list, use
`source/explorer/SourceExplorerRedirect` for legacy `/source-explorer` links. Configure your deployment's instruments, bandpasses, groups, taxonomy,
and branding as needed.
The observation log reads the existing annotation documents directly.
