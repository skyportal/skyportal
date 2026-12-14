# Analysis

SkyPortal serves largely as a central place of record for astronomical data and as an interaction portal around such data. Whenever advanced analysis is needed on individual sources or groups of sources the standard procedure is for end users to download the relevant data, process this data offline, and then write back results as comments or annotations.

There are a few exceptions where SkyPortal does provide in-app analysis, namely interactive periodogram analysis for variable sources (visible from the photometry panel on the source page) and `PhotStats` (a table that accumulates basic photometry statistics on on sources, accessible via API).

## External Analysis Services

SkyPortal enables the establishment of 3rd party analysis services, which can be interacted with both programmatically and via the webapp. The basic idea is that data available to a user on a particular source can be sent externally (via POST request) for processing. The results of this processing are written back to SP asynchronously via a webhook. Those results can be displayed and queried in the webapp. SkyPortal also enables "requestless" analysis authenticated uploads if an analysis service is created using the `upload_only` flag.

Some example use cases contemplated:

- send a source to a 3rd party application which applies custom machine learning models to determine **classification** of that source
- **Light curve fitting** to template models
- **Redshift fitting** on spectra

### Creating a new Analysis Service

The first step is to tell SkyPortal where your analysis service lives (URL/port), what data it expects, what type of analysis it performs, etc.

```python
import requests

payload = {
    "name": "My Awesome RR Lyrae Fitter",
    "display_name": "My display name",
    "description": "We fit RRLyrae to templates",
    "version": "1.0"
    "contact_name": "I. M. Astronomer",
    "url": "http://amazing.analysis.edu:6801/analysis/rrl_analysis",
    "authentication_type": "header_token",
    "_authinfo": '{"header_token": {"Authorization": "Bearer MY_TOKEN"}}',
    "analysis_type": "lightcurve_fitting",
    "input_data_types": ["photometry", "redshift"],
    "upload_only": False,
    "optional_analysis_parameters": '{"rrl_type": ["ab", "c", "d", "e"}',
    'timeout': 60,
    "group_ids": [2, 4, 9]
}

header =  {'Authorization': 'token <token>'}
url = "http://localhost:5000/api/analysis_service"
r = requests.post(url, headers=header, json= payload)
analysis_id =  r.json()['data']['id']
```

Setting `upload_only` to True will set that service as providing the results of a 3rd party analysis that does not make explicit use of SkyPortal data. Setting `upload_only` to False will mean that SkyPortal will package and send data to an external service and that service sends back data via a webhook.

We support header-based authentication and those authentications described in the `requests` package. You can also GET parameters of an analysis by ID and also modify (PATCH) and delete analyses. By default we place a cap of 50 completed analyses per object per user/token. Old or outdated analyses should be deleted as appropriate.

### Starting a new Analysis (Webhook approach)

To kick off a new analysis on a source using a known `analysis_id`:

```
header =  {'Authorization': 'token <token>'}
url = f"http://localhost:5000/api/obj/{source_id}/analysis/{analysis_id}"
r = requests.post(url, headers=header)
```

This will assemble data on that source and send it to the 3rd party application host at the url specified when making the analysis service. It will also send a callback URL for the analysis service to send results over. This data will be stored by SkyPortal.

### What an Analysis Service returns

When a new analysis has completed it must post back the results as a JSON body to SkyPortal using the unique token embedded in the webhook URL (`callback_url`, e.g. `https://<skyportal_base>:5000/api/webhook/obj_analysis/555ce6d4-15cf...`).
The JSON response should have three keywords:

```python
("status",  "message", "analysis")
```

The webbook API looks for `status=="success"` to determine if the analysis should be considered a success or not; it's up to the analysis service to determine if the results should be considered trustworthy or not.

The "analysis" value should itself be an object containing some combination of three keywords:

```python
("inference_data", "plots", "results")
```

The "analysis" can also be empty an empty object. Theses values are used in the following way:

- **interfence_data** - an [`arviz` InferenceData](https://arviz-devs.github.io) object, containing at least a `posterior` group.
- **plots** - a list of plots (e.g. in png format) to be stored/shown.
- **results** - a freeform python object containing fitting results, such as best fit parameters, goodness-of-fit results, etc. This object should be packaged on the analysis end with `joblib.dump`.

All three of these data are encoded with `base64.b64encode` to facilitate the web transport from the service to SkyPortal. Stored data can be retrieved from SkyPortal with a GET request with the flag `includeAnalysisData=True` like:

```
url = https://<skyportal_base>:5000/api/obj/analysis/<int>?includeAnalysisData=True`
r = requests.get(url, headers=<token info>)
data = r.json()
```

So that the inference data can be retrieved
like:

```python
import arviz
f = open("tmp.nc", "wb")
f.write(base64.b64decode(data["analysis"]["inference_data"]["data"]))
f.close()
inference_data = arviz.from_netcdf("tmp.nc")
```

The plots can be retrieved like:

```python
for i, plot in enumerate(data["analysis"]["plots"]):
	f = open(f"tmp_{i}.{plot["type"]}", "wb")
	f.write(base64.b64decode(plot["data"]))
	f.close()
```

And the results data can be retrieved like:

```python
import joblib
results = joblib.load(base64.b64decode(data["analysis"]["results"]["data"]))
```

A valid POST will immediately invalidate the unique token so that analysis entry cannot be posted to again (the user can simply restart an analysis with different parameters if they wish).

### Summary cards

An analysis can carry a `summary_card` next to `results` and `plots` in its "analysis" object. SkyPortal draws it as a card on the source page, above the analysis table, and at the top of the analysis page, for the latest completed run of each service. The card is described as data, so a new model gets a card with no frontend change:

```python
"summary_card": {
    "version": 1,
    "title": "My classifier",                     # required
    "subtitle": "model v2 · 12 detections over 8.3 d",
    "prediction": {                               # optional
        "label": "SN_Ia",                         # None when the model gives no class
        "probability": 0.93,
        "classification": "Ia",                   # the class on a SkyPortal taxonomy
        "set": ["SN_Ia"], "coverage": 0.9,        # prediction set and its coverage
        "note": "why no class was given",
    },
    "blocks": [
        {"type": "scores", "title": "Class probabilities", "scores": {"SN_Ia": 0.93, "SN_CC": 0.05}},
        {"type": "flags", "items": [{"label": "Anomaly: not flagged", "level": "default", "hint": "..."}]},
        {"type": "meter", "title": "False alarms per year", "value": 3.2, "min": 400, "max": 0.3, "log": True,
         "marks": [{"value": 365, "label": "1/day"}, {"value": 1, "label": "1/year"}], "level": "default"},
        {"type": "table", "title": "Parameters", "columns": ["", "value", "68%"], "rows": [["x1", "0.3", "-0.1 to 0.7"]]},
        {"type": "text", "text": "Forecast skipped: one band only", "level": "default"},
    ],
}
```

`level` is one of `default`, `info`, `success`, `warning`, `error`. A `scores` block takes values between 0 and 1. A `meter` places `value` on an axis from `min` (left) to `max` (right), linear or logarithmic, shaded more strongly after each of its labelled `marks`. The strip is drawn when the `level` of the meter is `info`, `warning` or `error`; a meter at `default` or `success` shows its title and `caption` on one line ("no alarm" without a caption), so a quiet score takes no room. Blocks of an unknown type and malformed blocks are ignored.

The blocks above are always visible. A card can also carry a report, which opens from the card on the source page and is open on the analysis page. It is made of these blocks:

```python
{"type": "curves", "title": "Light curve and forecast", "x_label": "days from first detection", "y_label": "magnitude (AB)",
 "y_reversed": True, "note": "free text under the panel", "vlines": [{"x": 26.9, "label": "last detection"}],
 "series": [
     {"name": "g", "color": "#008000", "mode": "points", "x": [...], "y": [...], "y_err": [...]},
     {"color": "#008000", "mode": "line", "dash": True, "x": [...], "y": [...], "lower": [...], "upper": [...]},
 ]},
{"type": "bars", "title": "Class probability", "items": [{"name": "SN_Ia", "value": 0.93, "highlight": True}]},
{"type": "heatmap", "title": "Class probability as the detections arrived", "rows": ["SN_Ia", "SN_CC"],
 "columns": [3, 4, 5], "values": [[0.4, 0.6, 0.9], [0.6, 0.4, 0.1]], "x_label": "detections used", "show_values": False},
{"type": "plot", "index": 0, "caption": "a plot from `plots`, by its index"},
```

A `curves` block is the data panel: each series is a set of points (with `y_err`) or a line (with a `lower`/`upper` band), such as a light curve with a forecast or a set of spectra. It is drawn on the left and the other blocks on its right. A series is thinned to 2000 points, so a service should send spectra at the resolution of the page. The `alert` of a card (`{"text": "anomaly: one a month", "level": "warning"}`) is written at the right of its header.

A `curves` block can ask SkyPortal to draw the data of the source under its series, so a service sends only its model. With `"overlay": "photometry"` the detections of the source around the time span of the series are drawn as points, in AB magnitudes against MJD; a series that names its bandpass in `"filter"` shares its colour with the photometry of that filter, the colour of that filter on the photometry plot. With `"overlay": "spectrum"` the spectrum of the source is drawn under the series, and the spectrum and each series are divided by their median absolute flux; `"spectrum": {"observed_at": ..., "instrument_name": ...}` names the fitted spectrum, as in `model_spectrum_source`, and a source with one spectrum needs no name.

A service that sends no `summary_card` still gets a default card, built from what it returned: its first entry of `classifications` (or an annotation named `..._classification`) as the prediction, the `probabilities` and `predicted` of its JSON results (at the top level or under `classification`) as tiles on the card (with more than eight classes, also as bars in the report), the `verdict`, `status` and `reason` of the parts of its JSON results when it gives probabilities and no class, its `annotations` (without the name of the service in front and without the class and probabilities the card already shows) and the median and 68% interval of its `posterior_samples` as tables, its `model_lightcurve` over the photometry of the source and its `model_spectrum` over the fitted spectrum as data panels, and its plots. Every analysis service therefore has a card and takes part in the model comparison; a service sends its own `summary_card` to choose what the card shows. SkyPortal marks the card it builds with `"default": true`.

When a service has run more than once on a source, the report of its card also shows a heatmap of its class probabilities across the runs (up to the last 12), read from the cards of the earlier runs. A second heatmap follows the meters of the card across the same runs: each cell names the furthest mark the run reached ("10%", "1/week"), so the runs in which a score fired can be read at a glance. A card that carries its own `heatmap` keeps it. A `heatmap` can carry `labels`, a grid of the same shape as `values`, with the text of each cell, and a `level`, which sets the colour of its cells (the history of the meters is drawn at `warning`). A `meter` and a `heatmap` can also carry a `color` (`"#e11d6a"`), the service's own colour for the strip or the cells; the history of the meters takes the colour of the meter. A flag and the `alert` take a `color` in the same way, in place of the colour of their level.

When two or more services on a source return a `prediction`, SkyPortal also shows a model comparison card with the class, probability and prediction set of each service, and marks the services whose classes are incompatible. Classes are compared by `classification` when given, else by `label`, matching spelling variants (`Type II`, `SN-II`, `II`) and taxonomy `other names` (`TDE` and `Tidal Disruption Event`); two classes are compatible when they resolve to the same class or when one is an ancestor of the other on a taxonomy (`Ia` and `Supernova`). The card is returned as `summary_card` by `GET /api/obj/analysis/<id>?includeSummaryCard=true` and by `GET /api/obj/analysis?objID=<id>`. SkyPortal serves a card a service sent when it has `"version": 1`, a title, a list of typed blocks or a prediction, and at most 256 kB of JSON, and otherwise logs the reason and serves the default card. The source list returns the full card for the latest completed run of each service and, for older runs, only the `prediction` and the `scores`, `bars` and `meter` blocks that the run history reads. `plot` blocks are left out when the analysis has `show_plots` set to false.

### Upload an Analysis (non-webhook approach)

If an analysis service is set up to be `upload_only` then users can POST analysis results directly SkyPortal using the `/api/obj/<source name>/analysis_upload` endpoint. The data uploaded should be in the same format expected from the webhook-method analysis services (see "What an Analysis Service Returns" above). The POST can also contain directives about whether to show the plots and results (similar to the webhook-based analysis request).

As an example, a 3rd party analysis on the object named MySourceName using service number service_id can be uploaded as such:

```python
params={
  "status": "success",
  "message": "Ran this on my machine",
  "show_parameters": True,
  "analysis": {
    "plots": ...,
    "inference_data": ...,
    "results": {
      "format": "json",
      "data": {
        "external_provenance": {
          "hash": "23baef56",
          "spectrum_ids": [34, 68, 125],
          "model": "jsbFitter23"
        },
        "classification": "DY Per",
        "classification_proba": 0.94
      }
    }
  }
}

url = f"http://<url>:5000/api/obj/MySourceName/analysis_upload/{service_id}"
r = requests.post(url, headers={'Authorization':   'token uuid'}, json=params)
```

It is the responsibility of the 3rd party to maintain any provenance for the analysis (ie. what specific data was used to run the analysis), to delete outdated versions of the analysis on a given obj, and to avoid leaking sensitive data available to the 3rd party but not available to the groups that a specific analysis is attached to.

The `analysis` command can package a JSON object of parameters and PNG plots
for an existing upload-only analysis service. This example uses a BAGLE fit. The
plot list is a text file with one path per line. Relative plot paths are
resolved beside the list.

```bash
uv run python -m tools.import_survey_data \
  --host https://skyportal.example.org --group 42 --dry-run \
  analysis OB260001 --service 7 --model pspl_par --results results.json --plot-list plots.txt
```

### Getting specific analysis products programmatically

SkyPortal has an API endpoint that allows programmatic access to GET products (plots, results, and posterior visualization) produced by an analysis service.
The GET endpoints are:

Plots (return an image to display):

```
http://<skyportal_base>:5000/api/obj/analysis/<analysis_id>/plots/<plot_number>
```

Posterior viz (ie. return a corner plot image to display):

```
http://<skyportal_base>:5000/api/obj/analysis/<analysis_id>/corner
```

(attach corner plot kwargs in the body of the GET)

Results (returned as a json):

```
http://<skyportal_base>:5000/api/obj/analysis/<analysis_id>/results
```

For example, to save the first plot of `analysis_id=32`, one can do something like this:

```python
import shutil
url = "http://localhost:5000/api/obj/analysis/32/plots/0"
r = requests.get(url, headers=header, stream=True)
if r.status_code == 200:
    with open('img.png', 'wb') as out_file:
        shutil.copyfileobj(r.raw, out_file)
```

## Supernova Fitter Example

SkyPortal ships with an example 3rd party analysis app to fit lightcurves with supernova models in `sncosmo` (see `services/sn_analysis_service/`). To use it locally, load the demo data to create an analysis service entry that establishes the SN fitter microservice:

```
make load_demo_data
```

Then start an analysis on a source like (in Python):

```python
import requests

header =  {'Authorization': 'token <token>'}
url = "http://localhost:5000/api/obj/ZTF21aaqjmps/analysis/1"
params = {"url_parameters": {"source": "nugent-sn2p"}}
r = requests.post(url, headers=header, json=params)
```

Get the results

```
url = f"http://localhost:5000/api/obj/analysis/{r["data"]["id"]}?includeAnalysisData=True"
r = requests.get(url, headers=<token info>)
data = r.json()
```

## Excluding groups from automated spectrum fitting

A spectrum-upload default analysis can skip spectra shared with selected groups.
Set `excluded_group_ids` in its `source_filter` when creating the rule or editing
it through `PATCH /api/analysis_service/{service_id}/default_analysis/{rule_id}`.
For example:

```json
{
  "source_filter": {
    "spectrum": "any",
    "wavelength_range": [4000, 9500],
    "excluded_group_ids": [42]
  }
}
```

An excluded group takes priority when a spectrum is also shared with an allowed
group. This affects new uploads and leaves manual analysis available.

## Summaries

[Analysis services](#external-analysis-services) in SkyPortal can be declared as providing a summary of a source. When `is_summary` is `True` in an analysis service, the results of an analysis using this service will be stored in the `obj.summary` and `obj.summary_history` (akin to how redshifts are stored and updated). If the associated analysis is deleted then it will be removed from `obj.summary_history`. The frontend allows a user to see the summary history and edit the results of a summary analysis.

### AI Summarization

Following the dramatic quality, speed, and cost improvements of publicly assessable large language models (LLMs), the ability to programmatically summarize what is known about (many SkyPortal) sources became feasible. Shipped with SkyPortal is a microservice served by default at the endpoint `http://localhost:7003/summarize`. This service packages source information such as comments, redshift, and classification, and obtains a human-readable summary by wrapping the ChatGPT API from OpenAI. Summaries (AI or human generated) appear below the source name on the source page and can be returned as part of a query on `objs`.

To use this service the SkyPortal config must set a valid API key from OpenAI to be shared with all users of the service or each individual user must supply their own API key and set the OpenAI integration to `active` in their user profiles. Specifics of the ChatGPT interaction (such as model, model parameters, and prompt) are established in the site-wide config. See the `openai_analysis_service` section of `analysis_services` in the config file.

Note: only data that the user who initiates a summary analysis has access to is shipped to the 3rd party. However summaries, like redshifts, are public on the source. So anyone who has access to the source can see the summaries. Users are advised to check for any sensitive information that might leak into summaries that other SkyPortal users might not know otherwise. If information has leaked in an AI summary they can delete the appropriate analysis and manually add a summary as they see fit.
