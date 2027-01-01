import { useEffect, useState } from "react";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import { makeStyles } from "tss-react/mui";
import SaveIcon from "@mui/icons-material/Save";
import TextField from "@mui/material/TextField";
import MenuItem from "@mui/material/MenuItem";
import EditIcon from "@mui/icons-material/Edit";
import IconButton from "@mui/material/IconButton";
import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import FormValidationError from "../FormValidationError";
import { useUpdatePhotometryMutation } from "../../ducks/photometry";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import SearchableValueSelect from "../SearchableValueSelect";

const useStyles = makeStyles()(() => ({
  SelectItem: {
    whiteSpace: "break-spaces",
  },
  saveButton: {
    textAlign: "center",
    margin: "1rem",
  },
}));

interface UpdatePhotometryProps {
  phot: {
    id?: string | number;
    obj_id?: string;
    mjd?: number;
    mag?: number;
    magerr?: number;
    limiting_mag?: number;
    filter?: string;
    magsys?: string;
    origin?: string;
    altdata?: Record<string, any>;
    ra?: number;
    dec?: number;
    ra_unc?: number;
    dec_unc?: number;
    assignment_id?: number;
    instrument_id?: number;
    [key: string]: any;
  };
  magsys: string;
}

const UpdatePhotometry = ({ phot, magsys }: UpdatePhotometryProps) => {
  const { classes } = useStyles() as any;
  const dispatch = useAppDispatch();
  const [updatePhotometry] = useUpdatePhotometryMutation();

  const { data: instrumentList = [] } = useGetInstrumentsQuery() as {
    data: any[];
  };

  const buildFormState = (p: UpdatePhotometryProps["phot"]) => ({
    mjd: p.mjd != null ? String(p.mjd) : "",
    mag: p.mag != null ? String(p.mag) : "",
    magerr: p.magerr != null ? String(p.magerr) : "",
    limiting_mag: p.limiting_mag != null ? String(p.limiting_mag) : "",
    filter: p.filter,
    instrument_id: p.instrument_id,
    origin: p.origin ?? "",
    altdata: p.altdata ? JSON.stringify(p.altdata) : "",
  });

  const [state, setState] = useState<any>(() => buildFormState(phot));

  const [dialogOpen, setDialogOpen] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [invalid, setInvalid] = useState(
    () => phot.mjd == null || !Number.isFinite(Number(phot.mjd)),
  );

  const selectedInstrument = instrumentList.find(
    (x: any) => x.id === state.instrument_id,
  );

  useEffect(() => {
    setInvalid(phot.mjd == null || !Number.isFinite(Number(phot.mjd)));
    setState(buildFormState(phot));
  }, [phot]);

  const handleChange = (e: any) => {
    const newState: any = {};

    if (e.target.name === "instrument_id") {
      const newInstrumentId = parseInt(e.target.value, 10);
      newState.instrument_id = newInstrumentId;

      const newInstrument = instrumentList.find(
        (x: any) => x.id === newInstrumentId,
      );
      if (newInstrument?.filters?.length > 0) {
        newState.filter = newInstrument.filters[0];
      } else {
        newState.filter = "";
      }
    } else if (
      e.target.name === "filter" ||
      e.target.name === "origin" ||
      e.target.name === "altdata"
    ) {
      newState[e.target.name] = e.target.value;
    } else {
      // Keep the raw string while editing so partial inputs like "58849."
      // survive re-renders; parseFloat happens at submit. Also accept "," as
      // decimal separator for non-dot locales.
      const raw =
        typeof e.target.value === "string"
          ? e.target.value.replace(",", ".")
          : String(e.target.value ?? "");
      newState[e.target.name] = raw;
      if (e.target.name === "mjd") {
        setInvalid(raw.trim() === "" || !Number.isFinite(Number(raw)));
      }
    }

    setState((prev: any) => ({
      ...prev,
      ...newState,
    }));
  };

  const handleSubmit = async (subState: any) => {
    setIsSubmitting(true);
    const toFloat = (v: any) => {
      if (v === null || v === undefined) return undefined;
      const trimmed = typeof v === "string" ? v.trim() : String(v);
      if (trimmed === "") return undefined;
      const n = Number(trimmed);
      return Number.isFinite(n) ? n : undefined;
    };
    const numericFields = ["mjd", "mag", "magerr", "limiting_mag"] as const;
    for (const key of numericFields) {
      const v = subState[key];
      if (
        v !== null &&
        v !== undefined &&
        String(v).trim() !== "" &&
        toFloat(v) === undefined
      ) {
        dispatch(showNotification(`${key} is not a valid number`, "error"));
        setIsSubmitting(false);
        return;
      }
    }
    const newState: any = {
      mjd: toFloat(subState.mjd),
      mag: toFloat(subState.mag),
      magerr: toFloat(subState.magerr),
      limiting_mag: toFloat(subState.limiting_mag),
      filter: subState.filter,
      instrument_id: subState.instrument_id,
      magsys,
    };

    if (subState.origin) {
      newState.origin = subState.origin;
    }
    if (subState.altdata) {
      try {
        newState.altdata = JSON.parse(subState.altdata);
      } catch {
        dispatch(showNotification("altdata must be valid JSON", "error"));
        setIsSubmitting(false);
        return;
      }
    }
    Object.keys(newState).forEach((key) => {
      if (
        newState[key] === null ||
        newState[key] === undefined ||
        newState[key] === ""
      ) {
        delete newState[key];
      }
    });

    if (
      newState?.limiting_mag === undefined &&
      newState?.mag === undefined &&
      newState?.magerr === undefined
    ) {
      dispatch(
        showNotification(
          "Please specify both mag and magerr, or a limiting_mag",
          "error",
        ),
      );
      setIsSubmitting(false);
      return;
    }

    if (
      (newState?.mag === undefined && newState?.magerr !== undefined) ||
      (newState?.mag !== undefined && newState?.magerr === undefined)
    ) {
      dispatch(showNotification("Please specify both mag and magerr", "error"));
      setIsSubmitting(false);
      return;
    }

    // preserved quantities
    newState.obj_id = phot.obj_id;
    newState.ra = phot.ra;
    newState.dec = phot.dec;
    newState.ra_unc = phot.ra_unc;
    newState.dec_unc = phot.dec_unc;
    newState.assignment_id = phot.assignment_id;

    if (newState?.mag === undefined) {
      newState.mag = null;
    }
    if (newState?.magerr === undefined) {
      newState.magerr = null;
    }
    if (newState?.limiting_mag === undefined) {
      newState.limiting_mag = null;
    }

    if (phot.id == null) {
      setIsSubmitting(false);
      return;
    }
    try {
      await updatePhotometry({
        id: phot.id,
        photometry: { ...newState },
      }).unwrap();
      dispatch(showNotification("Photometry successfully updated."));
      setDialogOpen(false);
    } catch {
      // error notification handled by the baseQuery
    }
    setIsSubmitting(false);
  };

  return (
    <>
      <IconButton
        data-testid="updatePhotometryIconButton"
        size="small"
        type="submit"
        onClick={() => {
          setInvalid(phot.mjd == null || !Number.isFinite(Number(phot.mjd)));
          setState(buildFormState(phot));
          setDialogOpen(true);
        }}
      >
        <EditIcon />
      </IconButton>
      <Dialog open={dialogOpen} onClose={() => setDialogOpen(false)}>
        <DialogTitle>Update Photometry</DialogTitle>
        <DialogContent>
          {invalid && (
            <FormValidationError message="Please enter a valid float" />
          )}
          <div style={{ marginTop: "0.75rem" }}>
            <TextField
              data-testid="updatePhotometryMJDTextfield"
              size="small"
              label="MJD"
              value={state.mjd}
              name="mjd"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
              slotProps={{
                htmlInput: { inputMode: "decimal" },
              }}
            />
          </div>
          <p />
          <div>
            <TextField
              data-testid="updatePhotometryMagTextfield"
              size="small"
              label="Magnitude"
              value={state.mag}
              name="mag"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
              slotProps={{
                htmlInput: { inputMode: "decimal" },
              }}
            />
          </div>
          <p />
          <div>
            <TextField
              data-testid="updatePhotometryMagerrTextfield"
              size="small"
              label="Magnitude Error"
              value={state.magerr}
              name="magerr"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
              slotProps={{
                htmlInput: { inputMode: "decimal" },
              }}
            />
          </div>
          <p />
          <div>
            <TextField
              data-testid="updatePhotometryLimitingMagTextfield"
              size="small"
              label="Limiting Magnitude"
              value={state.limiting_mag}
              name="limiting_mag"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
              slotProps={{
                htmlInput: { inputMode: "decimal" },
              }}
            />
          </div>
          <p />
          <div>
            <TextField
              data-testid="updatePhotometryOriginTextfield"
              size="small"
              label="Origin"
              value={state.origin}
              name="origin"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
            />
          </div>
          <p />
          <div>
            <TextField
              data-testid="updatePhotometryAltdataTextfield"
              size="small"
              label="Alternative json data"
              placeholder='{"note": "poor subtraction"}'
              slotProps={{ inputLabel: { shrink: true } }}
              value={state.altdata}
              name="altdata"
              onChange={handleChange}
              type="text"
              variant="outlined"
              fullWidth
            />
          </div>
          <p />
          <div className={classes.formField}>
            <SearchableValueSelect
              size="small"
              label="Instrument"
              options={instrumentList ?? []}
              value={state.instrument_id ?? null}
              onChange={(value) =>
                handleChange({ target: { name: "instrument_id", value } })
              }
              textFieldProps={{ "data-testid": "instrumentSelect" } as any}
              disableClearable
              fullWidth
            />
          </div>
          <p />
          <div>
            <TextField
              select
              size="small"
              label="Filter"
              value={state.filter ?? ""}
              onChange={handleChange}
              name="filter"
              data-testid="filterSelect"
              fullWidth
              slotProps={{ select: { MenuProps: { disableScrollLock: true } } }}
            >
              {selectedInstrument?.filters?.map((filt: any) => (
                <MenuItem
                  value={filt}
                  key={filt}
                  className={classes.SelectItem}
                >
                  {filt}
                </MenuItem>
              ))}
            </TextField>
          </div>
          <div className={classes.saveButton}>
            <Button
              secondary
              onClick={() => {
                handleSubmit(state);
              }}
              endIcon={<SaveIcon />}
              size="large"
              data-testid="updatePhotometrySubmitButton"
              disabled={isSubmitting || invalid}
            >
              Save
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
};

export default UpdatePhotometry;
