import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";
import { useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";

import type { InstrumentFormParams } from "../../ducks/instruments";
import { statusCategory } from "../followup_request/status";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const REQUEST_DAYS = 30;
const COMPLETED_DAYS = 14;

interface AwaitingItem {
  key: string;
  text: string;
}

const utcDate = (date: string) => dayjs.utc(`${date.replace(/Z$/, "")}Z`);

const by = (item: any) =>
  item.requester ? ` by ${item.requester.username}` : "";

export const awaitingItems = (
  source: any,
  instrumentList: any[],
  instrumentFormParams: InstrumentFormParams,
): AwaitingItem[] => {
  const lastHuman = (source.classifications ?? [])
    .filter((classification: any) => !classification.ml)
    .map((classification: any) => utcDate(classification.created_at))
    .reduce(
      (latest: dayjs.Dayjs | null, date: dayjs.Dayjs) =>
        !latest || date.isAfter(latest) ? date : latest,
      null,
    );
  const now = dayjs.utc();
  const unclassified = (item: any) =>
    !lastHuman || utcDate(item.created_at).isAfter(lastHuman);
  const recentlyCompleted = (item: any) =>
    utcDate(item.modified).isAfter(now.subtract(COMPLETED_DAYS, "day"));

  const requests = (source.followup_requests ?? [])
    .filter((request: any) => {
      const forms = instrumentFormParams[request.allocation?.instrument_id];
      if (
        request.payload?.request_type === "forced_photometry" ||
        (forms?.formSchemaForcedPhotometry != null && forms.formSchema == null)
      ) {
        return false;
      }

      const category = statusCategory(request.status);
      return (
        utcDate(request.created_at).isAfter(
          now.subtract(REQUEST_DAYS, "day"),
        ) &&
        (["pending", "submitted"].includes(category) ||
          (category === "complete" && recentlyCompleted(request))) &&
        unclassified(request)
      );
    })
    .map((request: any) => ({
      key: `request-${request.id}`,
      text: `${request.allocation?.instrument?.name} request (${
        request.status
      }${request.purpose ? `, ${request.purpose}` : ""}, ${utcDate(
        request.created_at,
      ).fromNow()}${by(request)})`,
    }));

  const assignments = (source.assignments ?? [])
    .filter(
      (assignment: any) =>
        ((assignment.status === "pending" &&
          !dayjs(assignment.run?.calendar_date).isBefore(
            now.subtract(1, "day"),
            "day",
          )) ||
          (assignment.status === "complete" &&
            recentlyCompleted(assignment))) &&
        unclassified(assignment),
    )
    .map((assignment: any) => ({
      key: `assignment-${assignment.id}`,
      text: `${
        instrumentList.find(({ id }) => id === assignment.run?.instrument_id)
          ?.name ?? "Observing"
      } run of ${assignment.run?.calendar_date} (${assignment.status}${
        assignment.purpose ? `, ${assignment.purpose}` : ""
      }${by(assignment)})`,
    }));

  return [...requests, ...assignments];
};

const AwaitingWarning = ({ items }: { items?: AwaitingItem[] | undefined }) => {
  const [expanded, setExpanded] = useState(false);
  if (!items?.length) return null;
  return (
    <Alert
      severity="warning"
      data-testid="awaitingClassificationWarning"
      sx={{ py: 0, fontSize: "0.8rem", "& .MuiAlert-icon": { fontSize: 18 } }}
    >
      Already awaiting classification:{" "}
      {expanded
        ? items.map(({ key, text }) => <div key={key}>{text}</div>)
        : items[0]!.text}
      {items.length > 1 && (
        <Box
          component="button"
          type="button"
          onClick={() => setExpanded(!expanded)}
          sx={{
            display: expanded ? "block" : "inline",
            ml: expanded ? 0 : 0.75,
            border: 0,
            p: 0,
            bgcolor: "transparent",
            font: "inherit",
            fontWeight: 600,
            color: "inherit",
            cursor: "pointer",
            "&:hover": { opacity: 0.75 },
          }}
        >
          {expanded ? "Show less" : `+${items.length - 1} more`}
        </Box>
      )}
    </Alert>
  );
};

export default AwaitingWarning;
