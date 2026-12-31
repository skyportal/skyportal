# Follow-up triggering

The vast majority of follow-up instruments will require some form of authentication. All such information is passed through the `altdata` variable of the `Allocation`s API. We briefly describe the authentication form the available telescopes take below:

- ATCA: Requests go to the ATCA rapid response service, which over-rides the running schedule for a NAPA project. The authentication takes the form `{"auth_token": "jwt", "email": "email", "project": "C1234", "http_username": "username", "http_password": "password"}`. ATCA staff issue the token (a JWT) and the HTTP credentials; the HTTP credentials are needed from outside the CSIRO network, and the email must be one listed on the OPAL proposal. Setting `"test": true` sends requests in test mode, where the service evaluates them but allocates no telescope time; `email_only`, `no_email`, `no_score_limit` and `no_time_limit` then tune the test. The service builds the CABB schedule from the requested bands and adds the calibrators, and the scheduled start and end times appear in the request status. Deleting a scheduled request cancels it with the service.
- ATLAS Forced Photometry: A user account must be made on https://fallingstar-data.com/forcedphot/, at which point the authentication takes the form `{"api_token": "testtoken"}`.
  SkyPortal saves the signed difference flux and its one-sigma uncertainty, so a source fainter than its reference image keeps its negative flux. Points with a poor PSF fit (chi/N above 10, or above (S/N / 10)² for bright sources) or no usable flux are saved as upper limits only. Submitting a new request for the same dates adds the measured fluxes to old records that contain only a limiting magnitude.
  By default the flux is measured on the difference images. Setting `"use_reduced": true` in the request (the form's "Measure on the images before subtraction") measures it on the reduced images instead: all the light at the position, including the host galaxy and close neighbors. Those points are stored with origin `fp_reduced` rather than `fp`, and are left out of the source's photometry statistics, the data sent to analysis services, TNS reports, GCN summaries and drafted reports.
- GEMINI (North and South): A user account must be created using Gemini's Observing Tool (see https://www.gemini.edu/observing). The authentication then takes the form `{"email": "email", "password": "password", "progid": "your_proposal_ID"}` where email and password are the credentials used to log in to the Observing Tool and progid is the program ID for the observations. Also, the user can submit an optional `{"template_ids": "1,2,3"}` (comma-separated list of integers) to specify the allowed template IDs to be used for the observations, when submitting follow-up requests to Gemini. If these are specified, the `template_id` specified when submitting a follow-up request must be one of the allowed template IDs. If not specified, any template ID can be used. Submitted observation requests can be monitored directly from Gemini's OT.
- GENERIC: There are three generic methods for distributing follow-up requests. The first is through `API`, where the user provides `{"notification_type": "API", "endpoint": "API_ENDPOINT", "api_token": "token"}` where API_ENDPOINT is the telescope API endpoint. The second is through `slack`, where the user provides `{"notification_type": "slack", "slack_workspace": "XXX", "slack_channel": "YYY", "slack_token": "ZZZ"}`, where workspace, channel, and token are the 3 components of a slack webhook URL.
  The third is by `email`, where the user provides `{"notification_type": "email", "email": "email_1@gmail.com,email_2@gmail.com"}`. Both `slack` and email also allow for `{"include_comments": True}` to indicate that comment text should also be shared in the message.
- KAIT: A username and password are passed as `{"username": "username", "password": "password"}`.
- LCO: A user account must be made on https://lco.global/, at which point the authentication takes the form `{"PROPOSAL_ID": "your_proposal_ID", "API_TOKEN": "testtoken", "API_ARCHIVE_TOKEN": "testarchivetoken"}`. The submission token is available directly from https://observe.lco.global while the archive token can be aquired by API:
  ```python
  ar = requests.post(
      "https://archive-api.lco.global/api-token-auth/",
      data={"username": username, "password": password},
  )
  ar_token = ar.json()["token"]
  ```
- LT: A proposal ID, username, and password are passed as `{"username": "username", "password": "password", "LT_proposalID": "your_proposal_ID"}`.
- MMA: There are two generic methods for distributing observation plans. The first is through API, where the user provides {"protocol": "http/https", "host": "host", "port": "port", "access_token": "token"}, and the second through scp, where the user provides {"host": "host", "port": "port", "username": "username", "password": "password", "directory": "output_directory"}.
- MMT BINOSPEC/MMIRS: The authentication takes the form `{"token": "token"}`. The token is provided by the MMT team.
- NICER: A username and password (as entered at https://heasarc.gsfc.nasa.gov/ark/nicertoo/) are passed as `{"username": "username", "password": "password"}`.
- ROMAN Forced Photometry: The photometry is measured by the `roman_forced_phot` analysis service of the [osg-skyportal-plugin](https://github.com/skyportal/osg-skyportal-plugin), which subtracts earlier Roman images from later ones. The authentication takes the form `{"analysis_service_id": 1}`, the ID of that analysis service. Share the service with the allocation's group, since only its members can start it.
- SALT: RSS long-slit requests are sent as blocks to an existing SALT proposal. The authentication takes the form `{"username": "username", "password": "password", "proposal_code": "proposal_code"}`, the credentials of a SALT account on that proposal. Setting `"playground": true` sends requests to the SALT playground server instead. Editing a request resubmits its block, which replaces it on SALT; SALT does not let a PI remove a block through its API, so requests cannot be deleted from SkyPortal. SALT does not take offsets, so a request acquiring on an offset star (k1 to k3, numbered as on the source's finding chart for Keck) points at the star with the slit through the transient; a position angle given with it must keep the transient on the slit. A finding chart uploaded with a request is sent along with the one SkyPortal draws.
- SLACK: As discussed further [here](slack.md), slack information is pass as `{"slack_workspace": "XXX", "slack_channel": "YYY", "slack_token": "ZZZ"}`.
- SOAR: A user account must be made on https://lco.global/, at which point the authentication takes the form `{"PROPOSAL_ID": "your_proposal_ID", "API_TOKEN": "testtoken"}`. The submission token is available directly from https://observe.lco.global.
- SPHEREx Forced Photometry: The authentication takes the form `{"username": "username", "password": "password"}`, an account on the [SPHEREx forced photometry service](https://tda.astro.columbia.edu:8080/docs) provided by its team. Setting `"daily_limit"` changes how many requests SkyPortal sends per day (50 by default). The background-subtracted fluxes are saved as one spectrum per SPHEREx visit, without the points the service flags.
- SWIFT Triggering: A username and password are passed as `{"username": "username", "secret": "password"}`.
- SWIFT XRT Reductions: A user account must be made with the Swift-XRT data products API platform (see https://www.swift.ac.uk/user_objects/register.php to register). The authentication then is the email of the user `"XRT_UserID": "swift_email"}` where swift_email is the email address used upon sign up.
- TAROT: The user needs to provide a request ID to link future created scenes to a request, a browser username and password to retrieve the login page, and a username and password to access the scene creation page. The data is passed as: `{"request_id": "request_id", "browser_username": "browser_username", "browser_password": "browser_password", "username": "username", "password": "password"}`. The request ID can be found by creating a new request or by listing all requests on the TAROT website. The credentials are provided by the TAROT team.
- TRT: The authentication takes the form `{"token": "token"}`. The token is provided by the TRT team.
- TTT: The authentication takes the form `{"username": "username", "password": "password", "proposal_id": "proposal_id"}`. All information can be found at their website [here](https://dto.ttt.lightbridges.es).
- For VLA Rubin Alert follow-up, set the VLA instrument's API class to `VLAAPI` and create a triggered allocation for the group that should have access. Leave `altdata` empty. When SkyPortal has the required Rubin alert metadata, the allocation offers a prefilled NRAO form that the requester reviews and submits. The demo configuration includes an `ALRT01` allocation.
- For a facility reached outside SkyPortal (email, Slack, its own website), set the instrument's API class to `MANUALAPI` and create an allocation with empty `altdata`. Requests are saved as submitted without being sent anywhere, and their status is set by hand from the request list.
- WENDELSTEIN: Covers Wendelstein 3KK and SEDM-FTW at the Fraunhofer 2m, and Wendelstein QHY600 at the 43cm, whose requests list their exposures per filter. Each request produces an observing script that the observer runs at the telescope, downloaded from `/api/followup_request/<id>/script`. The script is rendered from the request's current payload rather than stored, so editing a request and downloading again gives the corrected script. Wendelstein 3KK exposes its three arms as one filter each per sequence; the form offers each arm only the filters the instrument record carries for it. The authentication takes the form `{"api_key": "key", "project_id": "project"}` (a Redmine API key and the program's project identifier, plus optional `redmine_url`, `tracker_id` and `withdrawn_status_id`), and requests fail without the API key. Each request is filed in the observatory's Redmine with one issue per target: the first request opens it with the observing constraints, and requests on other instruments join it, adding their instrument and a comment that sums them up. The script, which names the issue, is attached as a file. A request on an instrument the open issue already lists is refused unless it asks for a new issue anyway. A new SEDM-FTW request for a target below declination -12 is refused unless it asks to be submitted anyway. Editing a request adds a comment and a new script file, and deleting it takes its instrument off the issue and closes the issue once none is left. Every hour, or on Retrieve, a request takes the outcome of its issue: completed once the observer sets it to Observed, otherwise the status it was closed with. To let requesters file the issue under one of the project's science cases, list their Redmine identifiers and names in the instrument's configuration data as `{"science_cases": {"z-lions": "Z+LIONS"}}`.
- SPRING: The authentication takes the form `{"username": "username", "password": "password", "program_name": "program_name", "program_api_key": "program_api_key"}`. SPRING is an optical camera on the WINTER telescope. The credentials are provided by the WINTER team.
- WINTER: The authentication takes the form `{"username": "username", "password": "password", "program_name": "program_name", "program_api_key": "program_api_key"}`. The credentials are provided by the WINTER team.
- ZTF Triggering: An API token for an admin user for [Kowalski](https://github.com/dmitryduev/kowalski) can be passed as `{"access_token": "your_token"}`.
- ZTF Forced Photometry: A user account must be made with the ZTF forced photometry service (see https://zwicky.tf/vgt). The authentication then takes the form `{"ipac_http_user": "http_user", "ipac_http_password": "http_password", "ipac_email": "email", "ipac_userpass": "password"}` where http_user and http_password are provided in the documentation and ipac_email and ipac_userpass are provided for the specific account. Note that IPAC's forced photometry database is updated once per hour, on the hour, and requests will only be available after this update.
  SkyPortal saves the signed difference flux and its one-sigma uncertainty
  for usable measurements from new requests. These values are available in
  the photometry download and can be combined with **Time bin** on the source
  plot. For old records that contain only a limiting magnitude, retrieve the
  original forced-photometry output or submit a new request to recover the
  measured fluxes.
  With `{"analysis_service_id": 1}` instead, the ID of a `ztf_forced_phot` analysis service of the [osg-skyportal-plugin](https://github.com/skyportal/osg-skyportal-plugin), requests go to that service, which subtracts and measures the images itself. Share the service with the allocation's group, since only its members can start it. It measures public images unless `irsa_username` and `irsa_password` hold an [IRSA](https://irsa.ipac.caltech.edu) account that sees the others (not the forced photometry account above). At most the newest 300 images in each filter are measured per request. With `stack_days` in the request, the images are averaged in windows of that many days (at most the newest 240 then), and the points are saved with the origin `fp_stacked`, apart from single images (`fp`).

In addition to sending requests to their respective API, the `SEDM`, `Swift`, `WINTER`, and `SPRING` APIs all take an optional `notification_type` field. This field can be set to `slack` to send a notification to a slack channel, or `email` to send one via email. If using `slack`, the user must provide `slack_workspace`, `slack_channel`, and `slack_token` fields, that are the 3 components of a slack webhook URL. If using `email`, the user must provide an `email` field (which can be a single email, or a comma separated list of emails). Both slack and email also allow for `include_comments` to be set to `True` to indicate that comment text should also be shared in the message. These additional fields can simply be added to the `altdata` dictionary along with the API-specific authentication information.

_We plan on adding this notification functionality to all follow-up instruments in the future._

When creating an allocation from the web interface, upon selecting an instrument the relevant `altdata` fields will be displayed in the form. When editing an existing allocation, these `altdata` fields will also be displayed, along with a new field `replace_altdata`. This checkbox field allows the user to choose whether to replace all altdata fields or update only the specified ones.

## Recording a source trigger

Use **Triggered** at the top of a source page to record a decision against a
SkyPortal observing allocation. For Chandra, use a triggered allocation
associated with the proposal and its ACIS or HRC instrument. A facility API
is optional. A submitted, queued, running, or completed observing request for
this source marks its allocation **Triggered** automatically. Use the request
link in the panel to open **Follow-up**. A draft, failed submission, or
forced-photometry request does not mark an allocation as triggered.

To record a decision without a qualifying request in SkyPortal, select the
instrument and mark the allocation **Triggered**, **Skipped**, or **Not set**.
A qualifying request takes precedence while it is in one of the statuses above.
Submit external requests through the facility's normal process.

You need **Manage allocations** and access to the source and allocation to
change the decision.

## Coordinated observing campaigns

A group admin with **Manage observation plans** can publish an observing campaign plan using `POST /api/campaign_plans/{group_id}`. Use a group that holds the participating facility allocations. Each publication creates a version. Versions are scoped to a group and trigger type. The latest version applies to new events when enabled. A version with `enabled: false` pauses new matches and existing campaigns retain their original versions.

Gravitational-wave follow-up is the first supported trigger type (`"trigger_type": "gw"`). The `campaign` service matches new production LVK/IGWN alerts after the localization is ready. It records the triggering notice, 90% credible area, distance, neutron-star probability (HasNS), and whether SkyPortal has a confirmed GRB association. The default cuts are 300 square degrees, 300 Mpc, and HasNS of at least 0.5. Set `max_distance_mpc` to `null` to allow events with no distance estimate. Set `require_grb` to `true` to wait for a confirmed association.

Each step supplies a unique `key`, `phase`, `allocation_id`, `start_minute`, `end_minute`, and its instrument-specific observation-plan `payload`. Times are minutes after the GW trigger. Use `prompt` for 0–60 minutes, `search` for 60–1440, and `characterization` for 1440–20160. SkyPortal sets the queue name and observing window. Use these optional rules to refer to steps listed earlier in the plan:

- `start_after` waits for verified execution of the earlier step.
- `cancel_if_observed` skips the step or requests removal of its facility queue after verified execution of the earlier step. Apply this rule to steps with equivalent observing goals.
- `fallback_for` releases the step when its primary fails, is canceled, or reaches its deadline without verified execution. A subsequently verified primary causes the fallback to be skipped or removed if still queued.

For example, this excerpt sends a wide-field search to the primary allocation first, then generates a backup plan in the same phase if the primary fails or its window ends. Replace the group and allocation IDs with those for your observing program and use each facility's supported payload fields.

```json
{
  "group_id": 42,
  "trigger_type": "gw",
  "steps": [
    {
      "key": "search-primary",
      "phase": "search",
      "allocation_id": 101,
      "start_minute": 60,
      "end_minute": 240,
      "auto_send": true,
      "payload": {
        "filters": "g,r",
        "filter_strategy": "block",
        "schedule_type": "greedy",
        "schedule_strategy": "tiling",
        "exposure_time": 120,
        "maximum_airmass": 2,
        "integrated_probability": 90
      }
    },
    {
      "key": "search-backup",
      "phase": "search",
      "allocation_id": 102,
      "start_minute": 60,
      "end_minute": 1440,
      "fallback_for": "search-primary",
      "payload": {
        "filters": "r",
        "filter_strategy": "block",
        "schedule_type": "greedy",
        "schedule_strategy": "tiling",
        "exposure_time": 180,
        "maximum_airmass": 2,
        "integrated_probability": 90
      }
    }
  ]
}
```

The event page lists matching campaigns in **Observation plans**. Approval is required before the service creates any requests. Requests use the normal SkyPortal observation plan queue and the event's latest LVK skymap. A step with `auto_send: true` is sent after plan generation when its facility adapter supports both submission and removal. With `auto_send: false`, the generated plan is available for an operator to submit during the step's window. An operator can stop the campaign from the same panel. A GCN retraction also stops future dispatch and initiates removal of outstanding facility requests.

To operate via API, use `GET /api/campaigns/event/{event_id}` and `POST /api/campaigns/{campaign_id}/decision` with `{"action":"approve"}` or `{"action":"stop"}`. The service verifies executions against the instrument, time window, planned fields, and filters. One exposure carrying the step's unique queue name satisfies the step. For facilities that omit queue names, such as ZTF, every planned field and filter needs an exposure in the window. An operator can also link verified exposures with `{"action":"confirm_execution","step":"search-primary","observation_ids":[12345]}`. The campaign stores those links and the confirming user. Check the facility directly when the campaign reports that a submission or cancellation needs review.

### Broker counterparts and target observability

Set `broker_filter_ids` to the SkyPortal IDs of filters on active brokers in the campaign group. Use filters with the GCN cross-match enabled so SkyPortal records event associations. Set `criteria.require_broker_match` to wait for a broker candidate cross-matched to the event before creating its pending campaign. The usual GW criteria and operator approval still apply.

Set a step's `counterpart` to `"candidate"` to accept a proposed or confirmed match, or to `"confirmed"` to wait for vetting. The step uses only instrument fields that cover the counterpart and runs through the gwemopt tiling planner with SkyPortal fields enabled. Rejected and ambiguous matches are excluded.

Set `check_observability: true` on a counterpart step to use the same visibility calculations as the observability page. ACROSS-linked instruments use ACROSS target visibility and exclude conflicts with published telescope schedules. Other fixed-site instruments use the ground calculation, which combines darkness and airmass and respects a tighter airmass limit in the step payload. Ground visibility estimates feasibility from the site. The facility queue handles availability and booking.

The planner receives the first suitable window long enough for the exposure. If no window fits, the step fails and its fallback can run. Unavailable observability results are retried during the step window. These checks apply to point targets. Native ACROSS ToO submission and visibility over an entire skymap remain separate integrations.

### Rehearsal and dry-run mode

Set `"mode": "rehearsal"` when publishing a plan to drill triggers, planning, fallbacks, and cancellations against mock or MDC GW alerts (`M...`/`MS...` superevent IDs or VOEvent `role="test"`). Rehearsal plans are versioned separately from production plans so both can stay enabled in the same group without colliding.

Rehearsal plans default to `"dry_run": true`, which generates observation plans and runs visibility checks normally while recording simulated dispatch and cancellation states instead of contacting facility queues (even for `auto_send: true` steps or manual queue actions). Set `"dry_run": false` on a rehearsal plan to exercise a live sandbox adapter against mock alerts. During an active rehearsal campaign, an authorized operator can post `{"action":"simulate_execution","step":"search-primary","outcome":"observed"}` (or `"outcome":"failed"`) to `/api/campaigns/{campaign_id}/decision` to test dependent steps, cancellations, and fallbacks. With `"dry_run": false`, a step already sent to the facility queue cannot be simulated.

### Point-target follow-up, quality gates, and per-step approval

- **Point-target follow-up steps:** Set `"request_kind": "followup"` on a counterpart step (`"counterpart": "candidate"` or `"confirmed"`) to dispatch a `FollowupRequest` (for example NICER, LCO, WINTER, SEDM, or another ground spectrograph) instead of a wide-field `gwemopt` observation plan. Target observability checks (`check_observability: true`) and dry-run rehearsal mode apply identically. Without `"auto_send": true` the request is prepared but not sent until an operator posts `{"action":"send_step","step":"..."}`. Facilities that cannot cancel a request can only be used this way. Queued `FollowupRequest` steps on facilities implementing `get` (such as LCO, SOAR, PS1, TAROT, TRT, Wendelstein, and SALT) are automatically polled every 5 minutes to advance completed steps to `observed` or release `fallback_for` backups on remote failure or expiration.
- **Per-step trigger advocate approval:** Set `"require_approval": true` (and optional `"approval_timeout_minutes"`) on steps that interrupt scheduled observations. When the step becomes ready, and its counterpart target is known and observable, it pauses in `awaiting_approval` until a trigger advocate posts `{"action":"approve_step","step":"..."}` or `{"action":"reject_step","step":"..."}` (or until the approval timeout expires and releases any `fallback_for` step).
- **Execution completeness and quick-look quality flags:** Execution confirmation and facility quick-look quality flags are tracked separately. Set `"min_observed_fraction"` (0–1) on an observation-plan step to require a minimum fraction of planned field/filter pairs. Set `"require_quality_check": true` (and optional `"accepted_quality": ["pass"]` or `["pass", "warn"]`) to hold dependent `start_after` steps and `cancel_if_observed` cancellations until quick-look quality flags arrive via `POST /api/observation/quality` or `{"action":"record_quality","step":"...","quality_status":"pass"}`; a `"fail"` quality status releases `fallback_for` backups.
- **Live public campaign and GCN event pages, data products, and credits:** Production plans can set `"auto_publish": true` (rehearsal plans require explicit manual publication) or operators can toggle visibility via `POST /api/campaigns/{id}/decision` with `{"action":"publish"}` / `{"action":"unpublish"}`. Published campaigns render live without login at `/public/campaigns`, `/public/campaigns/{id}`, and `/public/gcn/{dateobs}` (each supporting `?format=json`), aggregating campaign progress, linked data products, live GCN circular extractions (`GcnEventExtraction`), and automatically assembled credits: facilities (`Instrument`/`Telescope.acknowledgment`) and programs (`Allocation`) of the observed steps, brokers behind an actual counterpart match (`Broker.acknowledgment`), archives, and DOIs. Counterpart names, broker filter names, and facility messages are never shown on these pages. Register archive links, DOIs, or small quick-look attachments (up to 10 MB) via `GET`/`POST`/`DELETE /api/campaigns/{id}/products`.
