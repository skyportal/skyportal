# Usage

## Permissions

Access to resources in Skyportal is controlled in two ways:

- **ACLs** control which actions a user is allowed to perform: create a new user, upload spectra, post comments, etc.
- **Groups** are sets of sources that are accessible to members of that group
  - Members can also be made an _admin_ of the group, which gives them group-specific permissions to add new users, etc.
  - The same source source can belong to multiple groups

**Roles** are collections of _ACLs_, and are a convenient way of giving
users the same subset of permissions.

## Site announcements

Open **Other → Announcements** to read recent site notices. The newest notice
also appears in a dismissible banner for signed-in users.

Users with **System admin** permission can enter a title and message, choose
**Review announcement**, and confirm **Publish and email**. The message is
posted in the app and queued for delivery to active, non-bot accounts with a
valid contact email address. SkyPortal sends to each address individually.
Site announcement emails are independent of personal notification preferences.

Configure SMTP or SendGrid and run the notification queue service to deliver
emails. The Announcements page shows pending, sent, and failed counts to
system admins. Failed attempts are retried twice.

## Adding roles to users

- User permissions can be managed on the `/users/` page (click through from profile)

## Adding users to groups

- Groups membership can be managed on the `/groups/` page (click through from profile)

## Managing source classifications

On the frontend, classifications can be managed from an individual source page or a group sources page.

### On a source page:

- Scroll to Classifications, choose the desired group(s) for the classification from the Choose Group dropdown
- Select the desired taxonomy from the Taxonomy dropdown
- In the Classification dropdown, choose the appropriate label
- Assign a probability in the range [0, 1] in the Probability box
- Click SUBMIT to post the classification
- Classifications can be deleted using the trash bin button

### On a group sources page:

- Click the dropdown arrow to the left of a source id
- Under Post Classifications, select a taxonomy from the dropdown
- Select one of the Nonstellar or Stellar variable categories
- The resulting dropdown contains sliders for each classification that can be dragged to the desired probability among [0, 0.25, 0.5, 0.75, 1]
- If Normalize Probabilities is toggled, probabilities on a given level of the taxonomy will be scaled to sum to unity
- Click SUBMIT CLASSIFICATIONS when finished

### Programmatic access:

- The API allows classifications to be managed using HTTP requests (see <https://docs.skyportal.io/api.html>).
- The `GET` request allows existing classifications for a source with id `source_id` to be retrieved:

```
status, data = api(
        'GET',
        f'sources/{source_id}/classifications',
        token=classification_token
    )
```

- The `POST` request uploads new classifications for multiple sources using the following structure:

```
data = {
         'classifications': [
             {
                 'obj_id': public_source.id,
                 'classification': 'Algol',
                 'taxonomy_id': taxonomy_id,
                 'probability': 1.0,
                 'group_ids': [public_group.id],
             },
             {
                 'obj_id': public_source.id,
                 'classification': 'Time-domain Source',
                 'taxonomy_id': taxonomy_id,
                 'probability': 1.0,
                 'group_ids': [public_group.id],
             },
         ]
     }
```

```
status, data = api(
         'POST',
         'classification',
         data=post_data,
         token=classification_token,
     )
```

- Classifications can be modified and deleted with the `PUT` and `DELETE` requests, respectively. These requests require the integer classification ID provided by the `GET` request. Both requests are made to the endpoint `'classification/{classification_id}'`.

## Team views

A team can turn on extra views for its members under **Extra views** on the
Teams page. The annotation explorer, observation log, and 2MASS cutout
are available while that team is active. Sources with an existing observation
log show it whenever the viewer has access.

## Source Explorer

**Source Explorer** in the sidebar plots photometric statistics, such as rise
rate and peak magnitude, for sources chosen by classification, group, or
object list, and shows their light curves, overlays, colors, and spectra.

For members of a team with the annotation explorer turned on, the **Table** and
**Scatter plot** tabs filter the sources saved to the active team's groups by
their fields and group-visible annotations. Choose which columns to display,
save column presets, or export the matching rows as CSV; the scatter plot uses
the same filters, with a choice of axes, colors, and error bars. When the
annotations include microlensing fits, the table opens on the Roman GBTDS
events (and the OGLE events, when there are any) with t0, tE, piE, and rho, and
**Long tE events (recent)** plots events with tE above 100 days and t0 in the
last three years. Share the URL to share the settings. The table and plot can lag
new sources and annotations by a few minutes, or longer on the first view after
a break; **Refresh** reloads them now.

## Source notebooks

**Download notebook**, under the photometry plot on a source page, makes a Jupyter
notebook with the source, its photometry in AB magnitudes and fluxes, its
spectra and its annotations, limited to what you can access. The notebook plots
the light curve and spectra and lists the annotations. **Download notebook**
saves it as an `.ipynb` file. **Open in Colab** copies a cell with the same data
and opens [tools/source_notebook.ipynb](https://github.com/skyportal/skyportal/blob/main/tools/source_notebook.ipynb)
in Google Colab; paste the cell over the first code cell, then run all cells.
Colab runs on Google's servers, so the data goes there with the cell.

**Jupyter notebook**, beside **Interested** at the top of the source page, opens
the same notebook in SkyPortal at `/source/<id>/notebook`.
Python (Pyodide) runs in your own browser tab, with numpy, scipy, pandas,
matplotlib and astropy; it loads when you run the first cell. Cells read the
SkyPortal API as you; writes and requests to other sites are blocked. Your
cells last until you reload or close the tab, so use **Download** to keep them.

For heavier work, `run_analysis("service name", analysis_parameters={...})`
starts an analysis service on the source and `get_analysis_results(id)` loads
the results of a finished run; **Analyses** lists the runs. In the browser,
`run_analysis` and `upload_analysis` show a card and send nothing until you
press its button. In a downloaded notebook they send the request at once, with
your API token.

On this page the chat assistant sees the cells you wrote or ran, with their
output, and can write new ones for you to insert.

Administrators can turn this off, or load Python from their own server instead
of the jsDelivr CDN, under `app.notebook` in the configuration.

Set `REFRESH = True` in the first code cell to reload the data through the API.
The notebook then reads an API token from the Secrets panel in Colab
(`SKYPORTAL_TOKEN`), the `SKYPORTAL_TOKEN` environment variable, or a prompt.

## Observation logs

Use **Observation Log** on a saved source to record achieved exposure, seeing,
status, reduction details, and notes. The compact view and full-screen view
share the same data, and the full record is available as CSV. The panel shows
for teams that turn on the Observation log view.

Each group that saves the source keeps its own log. When the source is saved to
several groups, pick the group above the table. Members of that group with the
Annotate permission can create and edit its log while the group saves the source.

The API supports GET, POST, and PATCH at
`/api/sources/<id>/observation_log` and PUT and DELETE on individual rows
at `/api/sources/<id>/observation_log/<row-id>`. Pass `groupID` to choose the
group. Without it, the API uses the first group that has a log, then the first
group that saves the source.

To import a complete log for an existing source, POST an object containing
`import_snapshot` with the original log and `group_ids`. Each listed group gets
its own copy of the log. Each group must be private, have data discovery and automatic admission
disabled, and actively save the source. Each observation needs a unique row ID.
An identical retry returns the existing logs. A snapshot that would replace the
contents of an existing log returns HTTP 409. Check for snapshot support with
`GET /api/sources/<id>/observation_log?capabilities=true`.

To compare a historical Quality Details export to the current log, set
`SKYPORTAL_TOKEN` and run

```bash
uv run python tools/import_observation_log.py OB190017 \
  --host https://skyportal.example.org --input "Quality Details.csv" --dry-run
```

The importer writes a local review CSV. Remove `--dry-run` to create missing
rows. Use `--update-existing` to replace rows whose field values differ and
`--group-id` to choose which group's log to write.

## Plotting epoch astrometry

A source with a visible epoch astrometry annotation shows an **Epoch Astrometry**
panel with RA vs Dec, RA vs time, and Dec vs time. When the source has more than
one dataset, click a name to switch it on or off in all three plots, or
double-click it to show only that one.

Datasets are drawn on the same axes when their positions can be compared:

- offsets from the same `ra0` and `dec0`, or offsets that all leave them out
- Gaia scans with the same tangent point
- absolute positions

Units are converted to those of the first dataset; epochs stay in each dataset's
own time scale. Any other combination gets its own set of plots, because
SkyPortal does not shift offsets from one reference position to another. State
`ra0` and `dec0` (ICRS, degrees) for offsets when you know them: without them, a
constant shift between two datasets may not be real.

Upload a JSON document to `POST /api/sources/<source-id>/annotations` with an
`origin` beginning with `Epoch astrometry/` and explicit `group_ids` for the
intended audience. For example, this synthetic dataset uses one Gaia-style
epoch with a calculated across-scan coordinate.

```json
{
  "origin": "Epoch astrometry/Synthetic Gaia",
  "group_ids": [42],
  "data": {
    "instrument": "Synthetic Gaia",
    "coordinate_type": "gaia_scan",
    "coordinate_unit": "mas",
    "time_unit": "mjd",
    "time_scale": "TCB",
    "ra0": 270.125,
    "dec0": -30.25,
    "observations": [
      {
        "t": 58421.2,
        "centroid_pos_al": 1.2,
        "centroid_pos_error_al": 0.25,
        "calculated_pos_ac": -0.4,
        "scan_pos_angle": 45.0
      }
    ]
  }
}
```

Supply one row per epoch or CCD measurement. Convert the time to MJD in
the intended time scale and keep that scale in `time_scale`. For Gaia, `ra0`
and `dec0` are the dataset's ICRS tangent point in degrees.
SkyPortal rotates the local-plane positions and their supplied 1σ
uncertainties using the scan angle, measured east from north. The sky plot
uses equal scales for both offsets. The time plots show the projected
uncertainties for the plotted coordinate. When measured `centroid_pos_ac` is
available, it takes precedence over `calculated_pos_ac`. A supplied
`centroid_pos_error_ac` for a measured across-scan position contributes to the
time plot in quadrature. A calculated across-scan coordinate places the marker
on the plot and contributes no measured uncertainty. Those epochs use open
markers. A row with neither across-scan coordinate cannot be located on the
sky plane. See the [Gaia epoch astrometry data model](https://gea.esac.esa.int/archive/documentation/GDR4/Gaia_archive/chap_datamodel/sec_dm_astrometry/ssec_dm_epoch_astrometry.html).

For measured RA and Dec positions, use `coordinate_type` of `offset` or
`absolute`, with `coordinate_unit` of `mas`, `arcsec`, or `deg`. The
observation fields are `t`, `ra`, and `dec`, plus optional `ra_error` and
`dec_error` in the same units. The panel also accepts the MNTLEAF prototype's
`MNTLEAF_ASTROMETRY_` origins and `decimal year` epochs.

### Overlaying a best-fit model

Add a `model` object to the same astrometry annotation's `data`, with an
optional `name` and at least two predicted positions at distinct epochs.

```json
{
  "model": {
    "name": "Synthetic fit",
    "points": [
      { "t": 58421.2, "ra": 1.1, "dec": 0.5 },
      { "t": 58451.2, "ra": 1.4, "dec": 0.8 }
    ]
  }
}
```

Use the dataset's epoch format, time scale and coordinate units. For Gaia,
`ra` and `dec` are east and north offsets in mas from the same ICRS tangent
point, already expressed in the sky plane. Supply the fitted trajectory from
your analysis. SkyPortal connects those samples in epoch order and overlays
the dashed curve in all three views. **Show best-fit model** controls the
overlay without changing the measurements or their error bars.

## Binning photometry in time

On a source's photometry plot, use **Time bin** in the magnitude or flux view
to combine measurements over a fixed duration. Each source, instrument,
filter, and origin is binned separately. The plot uses an inverse-variance
weighted mean in flux and shows the propagated one-sigma uncertainty.
Hover over a combined point to see how many measurements contributed.

When binning is on, forced photometry contributes every signed flux measurement
with a valid uncertainty, including measurements below 3σ. ZTF points with
different reference images are stacked separately when the reference IDs are
available. The plot applies the detection threshold to the combined flux and
shows a 5σ upper limit for a bin below the threshold. Upper-limit-only records
stay at their original times.

In the flux view, **Show negative flux** displays signed flux values, including
the values of bins below the detection threshold. Choose **Off** to return to
individual measurements. Binning changes only the plot.

## Spectral energy distribution

The **SED** tab of a source's photometry plot shows flux against wavelength,
one point per source, instrument, filter, and origin. A point is the
inverse-variance weighted mean of the measured fluxes. Below 3σ it becomes an
upper limit, drawn 3σ above the mean flux or above zero. A series with no
measured flux shows its deepest limiting magnitude. Rejected photometry is
left out.

Use **Time window** to combine only the measurements close in time, which a
variable source or a transient needs. The window opens on the epoch with the
most filters, and the slider moves it. **Y axis** switches between the flux
density F<sub>ν</sub> and νF<sub>ν</sub>.

A point sits at the effective wavelength of its bandpass, or at the exact
frequency of a radio point uploaded with `frequency_ghz`. The far-infrared and millimeter bands of
Spitzer (`irac-*`, `mips-*`), Herschel (`pacs-*`, `spire-*`) and ALMA
(`alma-band*`) are tophats defined under `additional_bandpasses` in the
config.

## Important Makefile targets

Run `make` to get a list of Makefile targets. Here are some commonly
used ones:

General:

- help : Describe make targets

DB preparation:

- db_init : Create the databases if they don't exist yet
- db_clear : Drop and re-create the databases, wiping all data, and permanently delete the associated data on disk (cache, thumbnails, comment attachments, localizations, photometric series, analysis products). Asks for confirmation.

Neither creates the tables: `make run` does it on startup.

Launching:

- run : Launch the web application
- log : Tail all log files

Testing:

- test : Launch web app & execute frontend tests
- test_headless : (Linux only) The above, but without a visible browser

Monitoring:

- memory : Show the memory used by each service
- memory-watch : The above, refreshed until Ctrl-C

## Code formatting / linters

To set up `pre-commit` for automatically reformatting Python and JavaScript changes, make sure you have installed the dev dependencies (`uv sync --inexact --group dev`, see [Developer notes](dev.md)) and then run `uv run pre-commit install`.

`pre-commit` is run each time a new change is committed. If an error can be fixed automatically (such as a spacing issue), the tool does that automatically, and you can re-attempt the commit. Otherwise, you may have to make the change manually.

## Reviewing source anomalies

An anomaly queue ranks a group's recent sources by how unusual their light curves
are, and learns from the group's reviews. Group admins manage the queues under
**Settings** on the group page: choose an instrument, one or more bands and a time
window, then use the switch to turn the queue on or off. Each queue shows when it
last ran, how many sources it scored, and a link to its ranking in the Source List.

A queue considers up to 5000 sources saved to the group within its window, and
photometry shared directly with the group over the same period. A source needs
detections at five distinct epochs across the selected bands, and a band needs
two epochs to contribute. Each band's median magnitude is subtracted before the
bands are combined, so differences in typical brightness do not look like
variability. The initial ranking uses the light curve's magnitude range, time
span and change in brightness.

Group members with the **Annotate** permission record one group verdict per
source in the **Anomaly review** column. **Interesting** raises sources with
similar light curves, **Routine** lowers them, and **Skip** only removes the
source. A reviewed source leaves the ranking at once. Untick **Scored only** to
see reviewed sources again and change a verdict.

A queue can also follow the comments of chosen group members. When one of them
comments on a source of the group with one of the queue's words, such as "wiggly"
or "rebrightening", the source moves to the top of the ranking and the **Anomaly
review** column quotes the comment, with a button to confirm it as
**Interesting**. A word matches wherever a word starts with it. Only comments made
within the window and visible to the whole group count. Nothing is recorded until
someone confirms, and because verdicts teach the queue about light curves, words
about spectra are best left out.

When a broker with similarity search is active (BOOM, for ZTF objects), the queue
also raises sources of the group that resemble at least two marked as
**Interesting** or flagged by a comment and not yet reviewed, and the column says
which. Only sources saved within the window
and among the ten closest matches of each count. This raises them as much as a matching
light curve would, so commented sources still come first.

The `anomaly_review` service rescores each queue every hour, and within seconds
of a new verdict. Turning a queue off withdraws its scores and keeps the verdicts
for when it is turned back on.
