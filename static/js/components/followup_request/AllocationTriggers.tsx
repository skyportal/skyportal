import { skipToken } from "@reduxjs/toolkit/query";
import { useGetProfileQuery } from "../../ducks/profile";
import { type MouseEvent, useState } from "react";
import Box from "@mui/material/Box";
import Chip, { type ChipProps } from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Link from "@mui/material/Link";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import Typography from "@mui/material/Typography";
import { getContrastRatio, type Theme } from "@mui/material/styles";

import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import {
  usePutGcnTriggerMutation,
  useDeleteGcnTriggerMutation,
} from "../../ducks/gcnEvent";
import {
  useGetAllocationsQuery,
  useGetAllocationsApiObsplanQuery,
} from "../../ducks/allocations";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import {
  useGetSourceAllocationTriggersQuery,
  useSetSourceAllocationTriggerMutation,
} from "../../ducks/source";
import Button from "../Button";
import softButtonsSx from "../softButtons";
import EventInfoRow from "../gcn/EventInfoRow";
import FieldLabel from "../source/FieldLabel";
import { emptyChipSx } from "../source/EditDialog";
import {
  allocationTriggerState,
  assignmentTriggerRuns,
  followupTriggerCounts,
  sortInstrumentNames,
  type FollowupTriggerRequest,
  type TriggerAssignment,
  type TriggerSpectrum,
} from "./allocationTriggerState";

const STATE_LABELS: Record<string, string> = {
  triggered: "Triggered",
  passed: "Skipped",
  not_set: "Not set",
};

const STATE_OPTIONS = [
  { state: "triggered", idSuffix: "triggered", value: true },
  { state: "passed", idSuffix: "passed", value: false },
  { state: "not_set", idSuffix: "not-set", value: null },
];

const stateChipSx = (state: string) => (theme: Theme) => {
  if (state === "not_set") return { fontWeight: 500, color: "text.secondary" };
  const { success, error, common } = theme.palette;
  const green = success.main;
  const red =
    getContrastRatio(error.main, common.white) >= 3 ? error.main : error.dark;
  const background =
    state === "mixed"
      ? `linear-gradient(120deg, ${green} 50%, ${red} 50%)`
      : state === "triggered"
        ? green
        : red;
  return {
    fontWeight: 500,
    color: common.white,
    background,
    "&.MuiChip-clickable:hover": { background, filter: "brightness(0.9)" },
  };
};

const StateChip = ({ state, ...props }: ChipProps & { state: string }) => (
  <Chip
    size="small"
    variant={state === "not_set" ? "outlined" : "filled"}
    sx={stateChipSx(state)}
    {...props}
  />
);

const dialogSlotProps = {
  paper: {
    sx: (theme: Theme) => ({ borderRadius: "12px", ...softButtonsSx(theme) }),
  },
};

const tableSx = {
  "& .MuiTableCell-root": { borderColor: "divider", px: 1, py: 1 },
  "& .MuiTableCell-head": {
    py: 0.5,
    color: "text.secondary",
    fontSize: "0.75rem",
    fontWeight: 500,
  },
  "& .MuiTableBody-root .MuiTableRow-root:last-of-type .MuiTableCell-root": {
    borderBottom: 0,
  },
};

interface AllocationTriggersProps {
  gcnEvent?: any;
  sourceId?: string;
  followupRequests?: FollowupTriggerRequest[];
  assignments?: TriggerAssignment[];
  spectra?: TriggerSpectrum[];
  onShowFollowup?: () => void;
  readOnly?: boolean;
  showTriggered?: boolean;
  showPassed?: boolean;
  showUnset?: boolean;
  showTitle?: boolean;
}

const AllocationTriggers = ({
  gcnEvent,
  sourceId,
  followupRequests = [],
  assignments = [],
  spectra = [],
  onShowFollowup,
  readOnly = false,
  showTriggered = true,
  showPassed = false,
  showUnset = false,
  showTitle = false,
}: AllocationTriggersProps) => {
  const dispatch = useAppDispatch();
  const [putGcnTrigger] = usePutGcnTriggerMutation();
  const [deleteGcnTrigger] = useDeleteGcnTriggerMutation();
  const { currentData: sourceTriggers, isSuccess: sourceTriggersLoaded } =
    useGetSourceAllocationTriggersQuery(sourceId ?? skipToken);
  const [setSourceAllocationTrigger] = useSetSourceAllocationTriggerMutation();

  const { data: currentUser } = useGetProfileQuery();
  const { data: allocationListApiObsplan = [] } =
    useGetAllocationsApiObsplanQuery(undefined, { skip: Boolean(sourceId) });
  const { data: allocationList = [] } = useGetAllocationsQuery();

  const { data: instrumentList = [] } = useGetInstrumentsQuery();

  const [selectedInstrument, setSelectedInstrument] = useState<string | null>(
    null,
  );
  const [menuAnchor, setMenuAnchor] = useState<HTMLElement | null>(null);
  const [pending, setPending] = useState(false);

  const permission =
    !readOnly &&
    (currentUser?.permissions?.includes("System admin") ||
      currentUser?.permissions?.includes("Manage allocations"));

  const instNameLookUp: Record<string, any> = {};
  instrumentList?.forEach((instrumentObj: any) => {
    if (instrumentObj.name.trim().toUpperCase() !== "UVOT") {
      instNameLookUp[instrumentObj.id] = instrumentObj.name;
    }
  });

  const allocationLookUp: Record<string, any> = {};
  const allocations = sourceId
    ? allocationList.filter((allocation) =>
        allocation.types?.includes("triggered"),
      )
    : showUnset
      ? allocationListApiObsplan
      : allocationList;
  allocations.forEach((allocation) => {
    if (allocation.id == null || allocation.instrument_id == null) return;
    const name = instNameLookUp[allocation.instrument_id];
    if (name) allocationLookUp[allocation.id] = name;
  });

  const triggers = sourceId
    ? (sourceTriggers ?? [])
    : (gcnEvent?.gcn_triggers ?? []);
  const counts = followupTriggerCounts(followupRequests, spectra);
  const instruments_triggered: Record<string, any> = {};

  instrumentList.forEach((instrument: any) => {
    if (
      Object.values(allocationLookUp).includes(instrument.name) &&
      !Object.keys(instruments_triggered).includes(instrument.name)
    ) {
      instruments_triggered[instrument.name] = {
        triggered: "not_set",
        allocation_triggered: [],
      };
    }
  });

  Object.keys(allocationLookUp).forEach((allocation_id) => {
    const t =
      triggers.find(
        (trigger: any) => trigger.allocation_id === parseInt(allocation_id, 10),
      ) || null;
    if (instruments_triggered[allocationLookUp[allocation_id]] === undefined) {
      instruments_triggered[allocationLookUp[allocation_id]] = {
        triggered: "not_set",
        allocation_triggered: [],
      };
    }
    const followupCount = counts.get(Number(allocation_id)) ?? 0;
    const triggered = allocationTriggerState(t?.triggered, followupCount);
    const instrumentTrigger =
      instruments_triggered[allocationLookUp[allocation_id]];
    if (triggered !== "not_set") {
      if (instrumentTrigger.triggered === "not_set") {
        instrumentTrigger.triggered = triggered;
      } else if (instrumentTrigger.triggered !== triggered) {
        instrumentTrigger.triggered = "mixed";
      }
    }
    // first verify that there is an "allocation_triggered" array, if not create it
    if (instruments_triggered[allocationLookUp[allocation_id]] !== undefined) {
      instruments_triggered[
        allocationLookUp[allocation_id]
      ].allocation_triggered.push({
        triggered,
        followupCount,
        hasManualFlag: t !== null,
        allocation: [...allocationListApiObsplan, ...allocationList].find(
          (allocation: any) => allocation.id === parseInt(allocation_id, 10),
        ),
      });
    }
  });

  // Observing runs have no allocation, so their rows carry no manual flag.
  assignmentTriggerRuns(sourceId ? assignments : [], spectra).forEach(
    (runs, instrumentId) => {
      const name = instNameLookUp[instrumentId];
      if (!name) return;
      if (instruments_triggered[name] === undefined) {
        instruments_triggered[name] = {
          triggered: "not_set",
          allocation_triggered: [],
        };
      }
      const instrumentTrigger = instruments_triggered[name];
      instrumentTrigger.triggered = ["not_set", "triggered"].includes(
        instrumentTrigger.triggered,
      )
        ? "triggered"
        : "mixed";
      runs.forEach(({ run, count }) =>
        instrumentTrigger.allocation_triggered.push({
          triggered: "triggered",
          run,
          assignmentCount: count,
        }),
      );
    },
  );

  // now, bassed on the showTriggered, showPassed, and showUnset props, filter out the instruments_triggered object
  const filtered_instruments_triggered: Record<string, any> = {};
  Object.keys(instruments_triggered).forEach((instrument) => {
    if (
      showTriggered === false &&
      instruments_triggered[instrument].triggered === "triggered"
    ) {
      // empty
    } else if (
      showPassed === false &&
      instruments_triggered[instrument].triggered === "passed"
    ) {
      // empty
    } else if (
      showUnset === false &&
      instruments_triggered[instrument].triggered === "not_set"
    ) {
      // empty
    } else if (
      showTriggered === false &&
      showPassed === false &&
      showUnset === true &&
      instruments_triggered[instrument].triggered === "mixed"
    ) {
      // empty
    } else {
      filtered_instruments_triggered[instrument] =
        instruments_triggered[instrument];
    }
  });

  const shownInstruments = sortInstrumentNames(
    Object.keys(filtered_instruments_triggered),
  );
  const unsetInstruments = sourceId
    ? sortInstrumentNames(
        Object.keys(instruments_triggered).filter(
          (name) => instruments_triggered[name].triggered === "not_set",
        ),
      )
    : [];

  if (
    (sourceId && !sourceTriggersLoaded) ||
    !(shownInstruments.length || unsetInstruments.length)
  )
    return null;

  const updateTrigger = (allocationID: number, triggered: boolean | null) => {
    setPending(true);
    const request: Promise<unknown> = sourceId
      ? setSourceAllocationTrigger({
          sourceId,
          allocationID,
          triggered,
        }).unwrap()
      : triggered === null
        ? deleteGcnTrigger({ dateobs: gcnEvent.dateobs, allocationID }).unwrap()
        : putGcnTrigger({
            dateobs: gcnEvent.dateobs,
            allocationID,
            triggered,
          }).unwrap();
    request
      .then(() => {
        dispatch(showNotification("Trigger state updated successfully"));
        setSelectedInstrument(null);
      })
      .catch(() => {
        dispatch(showNotification("Error updating trigger state", "error"));
      })
      .finally(() => setPending(false));
  };

  const selectedAllocations =
    (selectedInstrument &&
      instruments_triggered[selectedInstrument]?.allocation_triggered) ||
    [];

  const followupLink = (text: string) => (
    <Link
      sx={{ display: "block" }}
      variant="caption"
      href="#followup-header"
      onClick={() => {
        setSelectedInstrument(null);
        onShowFollowup?.();
      }}
    >
      {text}
    </Link>
  );
  const hasRunRows = selectedAllocations.some((row: any) => row.run);
  const hasAllocationRows = selectedAllocations.some((row: any) => !row.run);

  const content = (
    <>
      <Box
        sx={{ display: "flex", flexWrap: "wrap", gap: 0.5 }}
        {...({
          name: sourceId ? "source_triggers-chips" : "gcn_triggers-chips",
        } as any)}
      >
        {shownInstruments.map((instrument) => (
          <StateChip
            state={filtered_instruments_triggered[instrument].triggered}
            label={instrument}
            key={instrument}
            id={`${instrument}_${filtered_instruments_triggered[instrument].triggered}`}
            clickable={Boolean(permission || sourceId)}
            onClick={() => {
              if (permission || sourceId) {
                setSelectedInstrument(instrument);
              } else {
                dispatch(
                  showNotification(
                    "You do not have permission to edit this GCN event allocation triggers",
                    "error",
                  ),
                );
              }
            }}
          />
        ))}
        {unsetInstruments.length > 0 &&
          (permission || !shownInstruments.length) && (
            <Chip
              size="small"
              variant="outlined"
              sx={emptyChipSx}
              label={shownInstruments.length ? "+ Instrument" : "None"}
              data-testid="setTriggerChip"
              {...(permission && {
                onClick: (event: MouseEvent<HTMLElement>) =>
                  setMenuAnchor(event.currentTarget),
              })}
            />
          )}
      </Box>
      <Menu
        anchorEl={menuAnchor}
        open={Boolean(menuAnchor)}
        onClose={() => setMenuAnchor(null)}
        slotProps={{ paper: { sx: { maxHeight: 320 } } }}
      >
        {unsetInstruments.map((instrument) => (
          <MenuItem
            key={instrument}
            dense
            onClick={() => {
              setMenuAnchor(null);
              setSelectedInstrument(instrument);
            }}
          >
            {instrument}
          </MenuItem>
        ))}
      </Menu>
      <Dialog
        open={selectedAllocations.length > 0}
        onClose={() => setSelectedInstrument(null)}
        slotProps={dialogSlotProps}
      >
        <DialogTitle>{selectedInstrument} trigger state</DialogTitle>
        <DialogContent sx={{ pb: 0 }}>
          <Table size="small" sx={tableSx}>
            <TableHead>
              <TableRow>
                <TableCell>
                  {hasRunRows
                    ? hasAllocationRows
                      ? "Allocation or observing run"
                      : "Observing run"
                    : "Allocation"}
                </TableCell>
                <TableCell>State</TableCell>
                {permission && hasAllocationRows && (
                  <TableCell align="right">Set to</TableCell>
                )}
              </TableRow>
            </TableHead>
            <TableBody>
              {selectedAllocations.map((allocationTrigger: any) => {
                if (allocationTrigger.run) {
                  const { run, assignmentCount } = allocationTrigger;
                  return (
                    <TableRow key={`run-${run.id}`}>
                      <TableCell>
                        <Typography variant="body2" sx={{ fontWeight: 500 }}>
                          Observing run {run.calendar_date}
                        </Typography>
                        {run.pi && (
                          <Typography
                            variant="caption"
                            component="div"
                            color="text.secondary"
                          >
                            PI: {run.pi}
                          </Typography>
                        )}
                      </TableCell>
                      <TableCell>
                        <StateChip
                          state="triggered"
                          label={STATE_LABELS["triggered"]}
                          id={`run-${run.id}_current`}
                        />
                        {followupLink(
                          `${assignmentCount} ${assignmentCount === 1 ? "assignment" : "assignments"}`,
                        )}
                      </TableCell>
                      {permission && hasAllocationRows && <TableCell />}
                    </TableRow>
                  );
                }
                const { allocation, followupCount, hasManualFlag } =
                  allocationTrigger;
                const stateOptions = STATE_OPTIONS.filter(({ state }) =>
                  followupCount > 0
                    ? hasManualFlag && state === "not_set"
                    : state !== allocationTrigger.triggered,
                );
                return (
                  <TableRow key={allocation?.id}>
                    <TableCell>
                      <Typography variant="body2" sx={{ fontWeight: 500 }}>
                        Allocation {allocation?.id}
                      </Typography>
                      <Typography
                        variant="caption"
                        component="div"
                        color="text.secondary"
                      >
                        {[`PI: ${allocation?.pi}`, allocation?.proposal_id]
                          .filter(Boolean)
                          .join(" · ")}
                      </Typography>
                    </TableCell>
                    <TableCell>
                      <StateChip
                        state={allocationTrigger.triggered}
                        label={STATE_LABELS[allocationTrigger.triggered]}
                        id={`${allocation?.id}_current`}
                      />
                      {followupCount > 0 &&
                        followupLink(
                          `${followupCount} follow-up ${followupCount === 1 ? "request" : "requests"}`,
                        )}
                    </TableCell>
                    {permission && (
                      <TableCell>
                        <Box
                          sx={{
                            display: "flex",
                            justifyContent: "flex-end",
                            gap: 0.75,
                          }}
                        >
                          {stateOptions.map(({ state, idSuffix, value }) => (
                            <Button
                              key={state}
                              secondary
                              size="small"
                              id={`${allocation?.id}_${idSuffix}`}
                              disabled={pending}
                              onClick={() =>
                                updateTrigger(allocation?.id, value)
                              }
                            >
                              {followupCount > 0
                                ? "Clear manual flag"
                                : STATE_LABELS[state]}
                            </Button>
                          ))}
                        </Box>
                      </TableCell>
                    )}
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </DialogContent>
        <DialogActions>
          <Button secondary onClick={() => setSelectedInstrument(null)}>
            Close
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
  if (!showTitle) {
    return <Box sx={{ display: "flex", alignItems: "center" }}>{content}</Box>;
  }
  return sourceId ? (
    <Box
      sx={{
        flexBasis: "100%",
        display: "flex",
        alignItems: "center",
        minHeight: 32,
        py: 0.25,
      }}
    >
      <FieldLabel>Triggered</FieldLabel>
      {content}
    </Box>
  ) : (
    <EventInfoRow label="Triggered">{content}</EventInfoRow>
  );
};

export default AllocationTriggers;
