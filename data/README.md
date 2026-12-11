# Datasets

These YAML files contain data for configuring SkyPortal instances.

Specifically, it contains:

- **Seeding data**: common telescopes, instruments, and a taxonomy. You
  will likely want to load this data for every deployed instance of
  SkyPortal, and can do so with the `make load_seed_data` command.

- **Demo data**: example data that illustrates the functionality of
  SkyPortal. This can be used for demonstrating the system, but
  will not be loaded into a research installation. Load this dataset using
  `make load_demo_data`.

## SN 2023ixf X-ray light curve

The demo source `SN2023ixf` includes all six modeled epochs in
[Table 1 of Nayana et al. (2025)](https://doi.org/10.3847/1538-4357/adc2fb).
The two energy bands are 0.3–10 and 0.3–30 keV. The demo preserves the joint
instrument labels and stores unabsorbed model flux in erg cm⁻² s⁻¹. The MJD
uses the authors' first-light epoch, 60082.833, plus the reported phase.
Flux and its two uncertainty bounds were exponentiated separately before
computing the error sizes. A joint-fit epoch can span more than one ObsID.
The source coordinates come from the
[Transient Name Server](https://www.wis-tns.org/object/2023ixf).
