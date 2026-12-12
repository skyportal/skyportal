# Usage

## Permissions

Access to resources in Skyportal is controlled in two ways:

- **ACLs** control which actions a user is allowed to perform: create a new user, upload spectra, post comments, etc.
- **Groups** are sets of sources that are accessible to members of that group
  - Members can also be made an _admin_ of the group, which gives them group-specific permissions to add new users, etc.
  - The same source source can belong to multiple groups

**Roles** are collections of _ACLs_, and are a convenient way of giving
users the same subset of permissions.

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

To set up `pre-commit` for automatically reformatting Python and JavaScript changes, make sure you have installed the dev dependencies (`uv sync --inexact --group dev`, see [Developer notes](dev)) and then run `uv run pre-commit install`.

`pre-commit` is run each time a new change is committed. If an error can be fixed automatically (such as a spacing issue), the tool does that automatically, and you can re-attempt the commit. Otherwise, you may have to make the change manually.

## Reviewing source anomalies

A deployment operator can publish an anomaly queue for a group using stored photometry.
Run this from the repository root with the SkyPortal environment and database config.

```sh
python -m jobs.score_anomaly_review -C config.yaml \
  --group-id 12 --author-id 34 --instrument-id 56 --band ztfr
```

Use a score author who belongs to the group. The job considers up to 500 sources
saved to that group in the last 30 days and photometry shared directly with the
group over the same period. Use `--days` and `--limit` to adjust the sample. A
source needs five distinct detections in the selected instrument and band.
The initial ranking uses the light curve's magnitude range, time span and
change in brightness.

Open the Sources link printed by the job. Reviewers with the **Annotate**
permission can record one group decision per source in the **Anomaly review**
column. **Interesting** raises the priority of nearby examples in feature space,
**Routine** lowers it, and **Skip** removes the source from the queue without
providing a training label. The next run updates the ranking and removes
reviewed sources from the scored queue. The annotation author can delete a
decision from the source page if the group needs to review the source again.

For an ongoing queue, schedule the job to run periodically. Scores expire
after 24 hours unless refreshed. Each group, instrument and band combination
has its own metric and decisions.
