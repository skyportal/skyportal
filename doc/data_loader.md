# Data loader

To populate SkyPortal with initial data, use `tools/data_loader.py`.
This is also used when doing `make load_seed_data` and `make
load_demo_data`.

The data loader reads a data file in YAML format. This YAML files
matches the SkyPortal API: each entry corresponds to an API endpoint,
and contains a list of objects to post (see `data/db_demo.yaml` for an
example).

## References

The attributes of a posted object can be saved as references:

```
groups:
  - name: Program A
    group_admins:
      - testadmin@cesium-ml.org
    =id: program_A
```

Here, the `id` field of the created group is stored as `program_A`.
This can now be used when, e.g., posting a telescope:

```
telescope:
  - name: Palomar 1.5m
    nickname: P60
    lat: 33.3633675
    lon: -116.8361345
    elevation: 1870
    diameter: 1.5
    skycam_link: http://bianca.palomar.caltech.edu/images/allsky/AllSkyCurrentImage.JPG
    group_ids:
      - =program_A
```

Endpoints can also contain references:

```
groups/=program_A/users:
  - username: viewonlyuser@cesium-ml.org
    admin: false

```

Here, the endpoint will become, e.g., `groups/6/users`.

## Files

Lists of objects to post can be loaded through a top-level file entry:

```
telescope:
  file: telescopes.yaml
```

If objects reference `png` files, those will be read in and posted as
b64-encoded bytes:

```
thumbnail:
  - obj_id: 14gqr
    ttype: new
    data:
      file: ../skyportal/tests/data/14gqr_new.png
```

CSV files are read as columns, each of which becomes an entry in the
posted object:

```
photometry:
  - obj_id: 14gqr_unsaved_copy
    file: phot.csv
    group_ids:
      - =program_A
```

Here, `phot.csv` has columns `filter`, `mjd`, etc., so each of those
would become an entry in the posted object, each with a list of
values.

## Chandra X-ray photometry

On a source page, open **X-ray Photometry** and select **Upload X-ray photometry**.
Choose Chandra ACIS or HRC, the quantity, and the groups that should be able to
view the measurements. You need the **Annotate** permission. Use one quantity
per upload. **Energy flux** is for observed flux and **Unabsorbed energy flux**
is for flux corrected for absorption. Both use erg cm⁻² s⁻¹. **Photon flux**
uses photons cm⁻² s⁻¹, and **Count rate** uses counts s⁻¹.

Export the reduced measurements from your analysis to a CSV with an observation
time in MJD and energy bounds in keV. For a measurement, fill in `value` and
optionally supply the lower and upper error sizes in the same units. For an
upper limit, fill in `upper_limit` and leave the measurement and errors blank.
A row can also include the Chandra observation ID.

```text
mjd,energy_min,energy_max,value,error_minus,error_plus,upper_limit,obsid
60620.25,0.5,7,2.4e-14,0.5e-14,0.7e-14,,28400
60631.72,0.5,7,,,,1.2e-14,28401
```

Use the energy bounds and limits reported by your reduction. Chandra CIAO's
[srcflux documentation](https://cxc.cfa.harvard.edu/ciao/ahelp/srcflux.html)
describes its available flux products and energy bands.

The plot draws separate series for each instrument and energy band. Uploads
are group-visible source annotations with an origin beginning with
`X-ray photometry/`. You can inspect or remove an upload in the source's
annotations, subject to your permissions.

## Importing source catalogs and annotations

Run `python -m tools.import_survey_data` from the repository root. Set
`SKYPORTAL_TOKEN` for the destination instance and supply the group IDs whose
members should have access. Repeat `--group` to select multiple groups.

A local catalog CSV takes `id`, `ra`, and `dec` columns. Coordinates are in
ICRS degrees. The importer creates missing sources and saves existing sources
to the requested groups. Give the data a provenance label with `--origin`.

```bash
uv run python -m tools.import_survey_data \
  --host https://skyportal.example.org --origin ExampleSurvey --group 42 --dry-run \
  sources --input sources.csv
```

Use `annotation <source-id> --input parameters.json` with the same options to
import a JSON object as a source annotation. Pass `--update-existing` to
replace the annotation from that origin. Both local file commands can preview
their data without contacting SkyPortal.

The built-in OGLE, MOA, KMTNet, and PRIME adapters replace `--origin` and
`--input` with `--survey`. For example, `--survey OGLE --group 42 --dry-run
sources 2026` reads an alert list for that year, and `--survey OGLE --group 42
--dry-run annotation OB260001` reads the survey fit parameters for an event.

The `footprint` command annotates sources with Roman GBTDS, Roman GPS, or
Euclid GBS membership. Use an environment with `pysiaf` for GBTDS detector
polygons. Preview the fields before writing them.

```bash
uv run python -m tools.import_survey_data \
  --host https://skyportal.example.org --group 42 --dry-run \
  footprint OB260001 --coverage gps euclid
```
