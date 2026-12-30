import { useState } from "react";
import { Link } from "react-router-dom";
import Chip from "@mui/material/Chip";
import TextField from "@mui/material/TextField";
import { alpha } from "@mui/material/styles";
import { makeStyles } from "tss-react/mui";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import Button from "../Button";
import { useUpdateSourceMutation } from "../../ducks/source";
import { useGetUsersQuery } from "../../ducks/users";
import EditDialog, { emptyChipSx } from "./EditDialog";

export const REDSHIFT_TYPES = [
  { value: "spectroscopic", label: "Spectroscopic" },
  { value: "photometric", label: "Photometric" },
];

const TYPE_LABELS: Record<string, string> = {
  spectroscopic: "spec-z",
  photometric: "photo-z",
};

const useStyles = makeStyles()((theme) => ({
  typeLabel: {
    fontSize: "0.75rem",
    color: theme.palette.text.secondary,
    marginBottom: "0.35rem",
  },
  typeChoice: {
    display: "flex",
    gap: "0.5rem",
  },
  typeOption: {
    flex: 1,
    padding: "0.45rem 0.75rem",
    border: `1px solid ${theme.palette.divider}`,
    borderRadius: 6,
    background: "transparent",
    color: theme.palette.text.secondary,
    font: "inherit",
    fontSize: "0.875rem",
    cursor: "pointer",
    "&:hover": {
      borderColor: theme.palette.text.secondary,
    },
  },
  typeSelected: {
    borderColor: theme.palette.primary.main,
    background: alpha(theme.palette.primary.main, 0.08),
    fontWeight: 600,
    "&:hover": {
      borderColor: theme.palette.primary.main,
    },
  },
  history: {
    borderTop: `1px solid ${theme.palette.divider}`,
    paddingTop: "0.75rem",
    display: "flex",
    flexDirection: "column",
    gap: "0.5rem",
    maxHeight: "14rem",
    overflowY: "auto",
  },
  historyTitle: {
    fontSize: "0.75rem",
    fontWeight: 600,
    color: theme.palette.text.secondary,
    textTransform: "uppercase",
  },
  historyRow: {
    display: "flex",
    justifyContent: "space-between",
    gap: "0.5rem",
    fontSize: "0.85rem",
  },
  historyMeta: {
    fontSize: "0.75rem",
    color: theme.palette.text.secondary,
    textAlign: "right",
  },
}));

interface RedshiftHistoryItem {
  set_at_utc: string;
  set_by_user_id: number;
  value?: number | null;
  uncertainty?: number | null;
  origin?: string | null;
  type?: string | null;
}

interface SourceRedshiftProps {
  source: {
    id?: string;
    redshift?: number | null;
    redshift_error?: number | null;
    redshift_origin?: string | null;
    redshift_type?: string | null;
    redshift_history?: RedshiftHistoryItem[] | null;
    host?: {
      name?: string | null;
      redshift?: number | null;
      redshift_error?: number | null;
    } | null;
    [key: string]: any;
  };
  readOnly?: boolean;
}

const zDigits = (zErr?: number | null) =>
  zErr && zErr > 0
    ? Math.min(6, Math.max(1, Math.ceil(Math.abs(Math.log10(zErr)))))
    : 4;

const formatZ = (z: number | string, zErr?: number | string | null) => {
  const err = zErr ? Number(zErr) : null;
  const digits = zDigits(err);
  return `${Number(z).toFixed(digits)}${
    err ? ` ± ${err.toFixed(digits)}` : ""
  }`;
};

const formState = (source: SourceRedshiftProps["source"]) => ({
  redshift: source.redshift != null ? String(source.redshift) : "",
  redshift_error:
    source.redshift_error != null ? String(source.redshift_error) : "",
  redshift_origin: source.redshift_origin ?? "",
  redshift_type: source.redshift_type ?? "",
});

const SourceRedshift = ({ source, readOnly = false }: SourceRedshiftProps) => {
  const { classes, cx } = useStyles();
  const dispatch = useAppDispatch();
  const [updateSource] = useUpdateSourceMutation();
  const [open, setOpen] = useState(false);
  const [state, setState] = useState(formState(source));
  const [isSubmitting, setIsSubmitting] = useState(false);
  const allUsers =
    useGetUsersQuery({ slim: true }, { skip: !open }).data?.users ?? [];

  const history = [...(source.redshift_history ?? [])].reverse();
  const hasRedshift = source.redshift != null;
  const hostRedshift = source.host?.redshift ?? null;
  const zValue = state.redshift.trim();
  const zErrValue = state.redshift_error.trim();
  const zInvalid = !zValue || !Number.isFinite(Number(zValue));
  const zErrInvalid =
    Boolean(zErrValue) &&
    (!Number.isFinite(Number(zErrValue)) || Number(zErrValue) < 0);
  const invalid = zInvalid || zErrInvalid;

  if (readOnly && !hasRedshift && !history.length) {
    return (
      <Chip size="small" variant="outlined" label="None" sx={emptyChipSx} />
    );
  }

  const openEditor = () => {
    setState(formState(source));
    setOpen(true);
  };

  const submit = async (payload: Record<string, any>) => {
    setIsSubmitting(true);
    const result = await updateSource({ id: source.id!, payload });
    setIsSubmitting(false);
    if ("error" in result) return;
    dispatch(showNotification("Source redshift successfully updated."));
    setOpen(false);
  };

  const save = () =>
    submit({
      redshift: zValue,
      redshift_error: state.redshift_error.trim() || null,
      redshift_origin: state.redshift_origin.trim() || null,
      redshift_type: state.redshift_type || null,
    });

  const clear = () =>
    submit({
      redshift: null,
      redshift_error: null,
      redshift_origin: null,
      redshift_type: null,
    });

  const setField = (e: React.ChangeEvent<HTMLInputElement>) =>
    setState({ ...state, [e.target.name]: e.target.value });

  const typeLabel = source.redshift_type
    ? TYPE_LABELS[source.redshift_type]
    : null;

  return (
    <>
      <Chip
        size="small"
        data-testid="redshiftChip"
        variant={hasRedshift ? "filled" : "outlined"}
        sx={hasRedshift ? undefined : emptyChipSx}
        label={
          hasRedshift
            ? [formatZ(source.redshift!, source.redshift_error), typeLabel]
                .filter(Boolean)
                .join(" · ")
            : "None"
        }
        onClick={openEditor}
      />
      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="Redshift"
        leftAction={
          !readOnly &&
          hasRedshift && (
            <Button
              secondary
              onClick={clear}
              disabled={isSubmitting}
              data-testid="nullifyRedshiftButton"
            >
              Clear
            </Button>
          )
        }
        actions={
          !readOnly && (
            <Button
              primary
              onClick={save}
              disabled={isSubmitting || invalid || !state.redshift_type}
              data-testid="updateRedshiftSubmitButton"
            >
              Save
            </Button>
          )
        }
      >
        {!readOnly && (
          <>
            <TextField
              data-testid="updateRedshiftTextfield"
              size="small"
              label="z"
              name="redshift"
              value={state.redshift}
              onChange={setField}
              error={Boolean(zValue) && zInvalid}
              autoFocus
              fullWidth
            />
            {hostRedshift != null && (
              <Button
                size="small"
                sx={{ alignSelf: "flex-start", mt: -1 }}
                onClick={() =>
                  setState((prev) => ({
                    ...prev,
                    redshift: String(hostRedshift),
                    redshift_error:
                      source.host?.redshift_error != null
                        ? String(source.host.redshift_error)
                        : "",
                    redshift_origin: source.host?.name ?? prev.redshift_origin,
                  }))
                }
                data-testid="useHostRedshiftButton"
              >
                Use host redshift
              </Button>
            )}
            <TextField
              data-testid="updateRedshiftErrorTextfield"
              size="small"
              label="z_err"
              name="redshift_error"
              value={state.redshift_error}
              onChange={setField}
              error={zErrInvalid}
              {...(zErrInvalid
                ? { helperText: "Must be a non-negative number" }
                : {})}
              fullWidth
            />
            <TextField
              data-testid="updateRedshiftOriginTextfield"
              size="small"
              label="Origin (optional)"
              name="redshift_origin"
              value={state.redshift_origin}
              onChange={setField}
              fullWidth
            />
            <div>
              <div className={classes.typeLabel}>
                {state.redshift_type
                  ? "Redshift type"
                  : "Redshift type (required to save)"}
              </div>
              <div className={classes.typeChoice}>
                {REDSHIFT_TYPES.map(({ value, label }) => (
                  <button
                    key={value}
                    type="button"
                    data-testid={`redshiftType_${value}`}
                    className={cx(
                      classes.typeOption,
                      state.redshift_type === value && classes.typeSelected,
                    )}
                    onClick={() =>
                      setState((prev) => ({ ...prev, redshift_type: value }))
                    }
                  >
                    {label}
                  </button>
                ))}
              </div>
            </div>
          </>
        )}
        {history.length > 0 && (
          <div className={classes.history} data-testid="redshiftHistory">
            <div className={classes.historyTitle}>History</div>
            {history.map((entry) => (
              <div
                key={`${entry.set_at_utc}-${entry.set_by_user_id}`}
                className={classes.historyRow}
              >
                <div>
                  <div>
                    {entry.value != null
                      ? formatZ(entry.value, entry.uncertainty)
                      : "Cleared"}
                  </div>
                  <div className={classes.historyMeta}>
                    {[entry.type ? TYPE_LABELS[entry.type] : null, entry.origin]
                      .filter(Boolean)
                      .join(" · ")}
                  </div>
                </div>
                <div className={classes.historyMeta}>
                  <Link to={`/user/${entry.set_by_user_id}`}>
                    {allUsers.find((u: any) => u.id === entry.set_by_user_id)
                      ?.username ?? entry.set_by_user_id}
                  </Link>
                  <div>
                    {`${entry.set_at_utc.slice(0, 16).replace("T", " ")} UTC`}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </EditDialog>
    </>
  );
};

export default SourceRedshift;
