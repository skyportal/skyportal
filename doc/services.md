# Services

SkyPortal runs as a set of supervised background processes. On `make run`, every
directory under `services.paths` (`baselayer/services/` and `services/`, plus any
[external service](external_services.md) you cloned) becomes a supervisor program.

## Disabling services

Everything runs by default. Name what you do not want in your `config.yaml`:

```yaml
services:
  disabled:
    - slack
    - thumbnail_queue
```

Or invert the choice, turning everything off and naming what to run:

```yaml
services:
  disabled: "*"
  enabled:
    - app
    - nginx
```

A name matching no service is ignored silently, so check the spelling below when
a service you meant to disable keeps starting.

A service that depends on a config setting is not started until that setting is
on, so there is no need to disable it. For the others, disabling saves a process
and its database connections, not CPU. The ones worth listing are those that
poll for something you do not use.

## baselayer services

| Service             | Role                                                                          | Disable                                    |
| ------------------- | ----------------------------------------------------------------------------- | ------------------------------------------ |
| `app`               | Tornado backends serving the API and the frontend, `server.processes` of them | Required                                   |
| `nginx`             | Reverse proxy in front of the app processes                                   | Required                                   |
| `migration_manager` | Applies alembic migrations at startup, then answers readiness checks          | Required                                   |
| `message_proxy`     | ZeroMQ proxy carrying internal messages to `websocket_server`                 | Required                                   |
| `websocket_server`  | Pushes live updates to open browsers                                          | Required                                   |
| `status_server`     | Serves the "being provisioned" page until the app answers                     | Never, it only serves the boot page        |
| `cron`              | Runs the jobs declared under `cron` in the config                             | No jobs declared                           |
| `external_logging`  | Tails the logs and forwards them to a remote syslog                           | Not shipping logs                          |
| `fake_oauth2`       | Stub Google OAuth provider for `server.auth.debug_login`                      | Real OAuth                                 |
| `rspack`            | Watches the frontend sources and rebuilds the bundle                          | Production, where the bundle is built once |

## SkyPortal services

| Service                            | Role                                                                                       | Disable                                           |
| ---------------------------------- | ------------------------------------------------------------------------------------------ | ------------------------------------------------- |
| `health_monitor`                   | Polls each app process and restarts the ones that stop answering                           | Supervising the processes yourself                |
| `pgbouncer`                        | Bundled connection pooler                                                                  | Not started without `database.pooler.enabled`     |
| `notification_queue`               | Delivers user notifications (email, SMS, Slack, push)                                      | Never, notifications stop being delivered         |
| `facility_queue`                   | Submits and polls follow-up requests to observing facilities                               | No follow-up                                      |
| `followup_status_refresh`          | Refreshes LCO, SOAR and Wendelstein requests and retries failed withdrawals every hour     | No follow-up                                      |
| `observation_plan_queue`           | Builds and submits the observation plans of the [MMA](mma.md) workflow                     | No MMA                                            |
| `recurring_apis`                   | Calls the `RecurringAPI` records users created                                             | Feature unused                                    |
| `reminders`                        | Delivers the reminders users set on sources, GCN events and shifts                         | Feature unused                                    |
| `thumbnail_queue`                  | Fetches SDSS/LS/PS1 cutouts for new objects                                                | No outbound network                               |
| `tns_retrieval_queue`              | Matches your objects against TNS reports                                                   | Idles without `app.tns.*`                         |
| `sharing_service_submission_queue` | Submits sources to TNS and Hermes for the sharing services                                 | No sharing service                                |
| `jpl_sbident_queue`                | Answers "is this a known minor planet?" through JPL SBIdent                                | Feature unused                                    |
| `gcn_service`                      | Consumes GCN Kafka notices                                                                 | Not started without the GCN credentials           |
| `gcn_skymap_retry`                 | Adds Fermi GBM skymaps published after their notice, checked every 2 minutes for a day     | Not started without the GCN credentials           |
| `gcn_crossmatch`                   | Crossmatches GCN alerts against sources, see [GCN crossmatch](gcn_crossmatch.md)           | Not started without `gcn_crossmatch.enabled`      |
| `ep_service`                       | Ingests candidates from the proprietary Einstein Probe feed                                | Not started without `einstein_probe.enabled`      |
| `scout_service`                    | Consumes the JPL Scout NEO ToO Kafka stream                                                | Not started without `scout.topic`                 |
| `neofixer_service`                 | Polls NEOFixer target lists and annotates solar system objects                             | Not started without `neofixer.enabled`            |
| `paper_corner`                     | Refreshes ADS paper matches for sources ingested from TNS                                  | Not started without an ADS or Valency token       |
| `tess_sector`                      | Loads TESS sector footprints and annotates coverage                                        | Not started without `tess.enabled`                |
| `mast_retrieval`                   | Adds new JWST and HST spectra from MAST to the saved sources they target                   | Not started without `mast.enabled`                |
| `roman_pointings`                  | Stores Roman WFI exposure footprints from MAST for coverage lookups                        | Not started without `roman_pointings.enabled`     |
| `roman_slitless`                   | Extracts new Roman WFI prism and grism spectra of saved sources from MAST                  | Not started without `roman_slitless.enabled`      |
| `broker_ingest`                    | Runs the ingestion loop of each active broker, see [broker ingestion](broker_ingestion.md) | Not started without `brokers.ingest_enabled`      |
| `hermes_skyportal_sync`            | Consumes the Hermes Kafka topic into sources and photometry                                | Not started without `app.hermes.sync.bot_user_id` |
| `pdl_service`                      | Watches a PDL receiver directory and ingests earthquake QuakeML                            | Not started without `pdl.enabled`                 |
| `slack`                            | Proxies Slack notifications so the token stays server-side                                 | No Slack integration                              |
| `assistant`                        | Answers posted assistant messages through the MCP endpoint                                 | No `app.assistant` configured                     |
| `openai_analysis_service`          | [Analysis](analysis.md) backend: LLM summaries and embeddings                              | No `AnalysisService` record points at it          |
| `sn_analysis_service`              | [Analysis](analysis.md) backend: supernova light curve fitting                             | No `AnalysisService` record points at it          |
| `ngsf_analysis_service`            | [Analysis](analysis.md) backend: NGSF spectral fitting                                     | No `AnalysisService` record points at it          |
| `spectral_cube_analysis_service`   | [Analysis](analysis.md) backend: spectral cube extraction                                  | No `AnalysisService` record points at it          |

## Scheduled Assistant Queries

With the assistant and `recurring_apis` services enabled, a query owner can set
an interval on **Assistant Queries**. **Run now** checks the saved query without
changing its next scheduled check. **History** shows the latest jobs, including
results produced in dry run. The `skybot` account and query owner need to belong
to the query's group.

For a GRANDMA GRB review, choose **Recent GRBs**, select the GRANDMA group, set
an interval of five minutes, and start with **Dry run**. An example prompt:

> Summarize the reported localization, T90, and optical evidence. Compare a
> reported localization radius with the working cut of less than 12 arcmin.
> Include its confidence level when available. Attribute measurements to their
> Notice or Circular. Distinguish optical detections from upper limits.
> Report missing T90 as unknown and leave the follow-up decision with the
> shifter.

Each check considers GRB-tagged events from the previous two days that the group
can see, including sitewide events. Under the same prompt and dry-run setting,
an event is reviewed again only when its localizations or circular extractions
change. Live results appear as group-visible bot comments on the GCN event.
The review uses the evidence already linked in SkyPortal.

## Paper Corner

Set `paper_corner.ads_token`, `paper_corner.valency_token` (a Valency Bond MCP
Bearer token from `https://app.valency.io`), or both in the deployment's private
config. Paper Corner automatically includes sources ingested from the Transient
Name Server (TNS) that are actively saved to the deployment's public group.

```yaml
app:
  homepage_widgets:
    PaperCorner:
      show: true
```

The service checks ADS and/or Valency Bond MCP (`paper_corner.valency_mcp_url`,
defaulting to `https://mcp.valency.io/`) titles and abstracts for TNS
designations, including both the AT and SN forms when applicable, and merges
duplicate records across providers by ADS bibcode, arXiv ID, DOI, and Valency
work ID. When `paper_corner.valency_token` is set, the Paper Corner dashboard
widget also exposes an interactive semantic/keyword search bar, and SkyPortal's
`/mcp` endpoint (and built-in Assistant) gains the read-only `search_literature`
tool. Each ADS search combines up to 20 designations
and fetches additional pages as needed. By default, a refresh runs hourly,
considers up to 1,000 sources, and makes at most 100 ADS requests including
pagination (`max_requests_per_refresh`) and 600 Valency requests
(`valency_max_requests_per_refresh`). Quota headers from either provider can
stop a refresh sooner, and a batch is cached only once every configured
provider has answered. Recently saved sources get priority,
and each designation is rechecked after at least seven days. The Front Page
shows five papers, and each eligible source has a Papers section with its cached
matches.
