import { useMemo, useState } from "react";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControl from "@mui/material/FormControl";
import FormHelperText from "@mui/material/FormHelperText";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import HelpOutlineIcon from "@mui/icons-material/HelpOutlineOutlined";
import Form, { Templates as MuiTemplates } from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";
import { getUiOptions } from "@rjsf/utils";
import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useGetProfileQuery } from "../../ducks/profile";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { useGetAllocationsApiClassnameQuery } from "../../ducks/allocations";
import { useSubmitFollowupRequestMutation } from "../../ducks/source";
import GroupShareSelect from "../group/GroupShareSelect";
import Button from "../Button";
import SearchableValueSelect from "../SearchableValueSelect";
import {
  isSomeActiveRangeOrNoRange,
  rangeIsActive,
} from "../allocation/AllocationTable";
import { localeSafeFields } from "./LocaleSafeNumberField";
import { allocationLabel } from "../../utils/format";
import VlaFollowupButton, { type VlaRubinAlert } from "./VlaFollowupButton";
import { MatchingSourceWarning } from "../source/AssociatedObjs";
import AwaitingWarning from "../classification_queue/AwaitingWarning";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
import EmptyText from "../EmptyText";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const DAY_MS = 24 * 3600 * 1000;

const utcString = (date: string | number) =>
  dayjs.utc(date).format("YYYY-MM-DD HH:mm:ss");

const parseUtcDate = (value: string): Date | null => {
  const parsed = dayjs.utc(value);
  return parsed.isValid() ? parsed.toDate() : null;
};

const MuiBaseInputTemplate = MuiTemplates.BaseInputTemplate as any;
const FollowupBaseInputTemplate = (props: any) => {
  const { schema, label, hideLabel } = props;
  if (hideLabel || !schema?.description) {
    return <MuiBaseInputTemplate {...props} />;
  }
  return (
    <MuiBaseInputTemplate
      {...props}
      label={
        <Box
          component="span"
          sx={{ display: "inline-flex", alignItems: "center", gap: 0.5 }}
        >
          {label}
          <Tooltip title={schema.description}>
            <HelpOutlineIcon sx={{ fontSize: "1rem", color: "gray" }} />
          </Tooltip>
        </Box>
      }
    />
  );
};

const MuiFieldTemplate = MuiTemplates.FieldTemplate as any;
const FollowupFieldTemplate = (props: any) => {
  const { schema, uiSchema } = props;
  const widget = getUiOptions(uiSchema).widget;
  // Fields rjsf renders with BaseInputTemplate, whose tooltip already shows the description.
  const usesTooltip =
    !schema?.enum &&
    ["string", "number", "integer"].includes(schema?.type) &&
    widget !== "textarea" &&
    widget !== "checkbox";
  return usesTooltip ? (
    <MuiFieldTemplate
      {...props}
      rawDescription={undefined}
      description={undefined}
    />
  ) : (
    <MuiFieldTemplate {...props} />
  );
};

// Keep stable: an inline object rebuilds rjsf's registry and erases "2.5" mid-typing.
const followupTemplates = {
  BaseInputTemplate: FollowupBaseInputTemplate,
  FieldTemplate: FollowupFieldTemplate,
};

// A required choice like a science case must not preselect its first option.
const defaultFormStateBehavior = { constAsDefaults: "skipOneOf" } as const;

const FIELDS =
  "& form.rjsf > .rjsf-field-object > .MuiFormControl-root > .MuiGrid-container";
const ITEM_FIELDS =
  "& .rjsf-field-array .rjsf-field-object > .MuiFormControl-root > .MuiGrid-container";
const formGridSx = {
  [FIELDS]: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(16rem, 1fr))",
    columnGap: 2,
  },
  [ITEM_FIELDS]: {
    display: "grid",
    gridTemplateColumns: "repeat(auto-fill, minmax(14rem, 1fr))",
    columnGap: 2,
    marginTop: 0,
  },
  [`${FIELDS} > .MuiGrid-root, ${ITEM_FIELDS} > .MuiGrid-root`]: {
    width: "auto",
    maxWidth: "none",
  },
  [`${FIELDS} > .MuiGrid-root:has(.rjsf-field-array, textarea)`]: {
    gridColumn: "1 / -1",
  },
};

const defaultGroupIds = (allocation: any) =>
  allocation?.default_share_group_ids?.length
    ? allocation.default_share_group_ids
    : [allocation?.group_id];

interface FollowupRequestFormProps {
  obj_id: string;
  instrumentList: any[];
  instrumentFormParams: Record<string, any>;
  vlaRubinAlert?: VlaRubinAlert;
  requestType?: string;
  associatedRequests?: any[];
  awaiting?: { key: string; text: string }[];
}

const FollowupRequestForm = ({
  obj_id,
  instrumentList,
  instrumentFormParams,
  vlaRubinAlert,
  requestType = "triggered",
  associatedRequests = [],
  awaiting,
}: FollowupRequestFormProps) => {
  const dispatch = useAppDispatch();
  const [submitFollowupRequestMutation] = useSubmitFollowupRequestMutation();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: allocationListApiClassname = [] } =
    useGetAllocationsApiClassnameQuery();
  const allGroups = useGetGroupsQuery().data?.all ?? [];
  const defaultAllocationId = (useGetProfileQuery().data?.preferences as any)
    ?.followupDefault;
  const [selectedAllocationId, setSelectedAllocationId] =
    useState<any>(undefined);
  const [selectedGroupIds, setSelectedGroupIds] = useState<any[] | null>(null);
  const [purpose, setPurpose] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [requestToConfirm, setRequestToConfirm] = useState<any>(null);

  const isForcedPhotometry = requestType === "forced_photometry";
  const schemaKey = isForcedPhotometry
    ? "formSchemaForcedPhotometry"
    : "formSchema";
  const canRequestVla = requestType === "triggered" && vlaRubinAlert != null;

  const allocations = useMemo<any[]>(
    () =>
      allocationListApiClassname.filter((allocation) => {
        const params = instrumentFormParams[allocation.instrument_id];
        return (
          allocation.types?.includes(requestType) &&
          (params?.[schemaKey] != null ||
            (canRequestVla &&
              params?.externalFollowupForm?.type === "vla_rubin"))
        );
      }),
    [
      allocationListApiClassname,
      instrumentFormParams,
      requestType,
      schemaKey,
      canRequestVla,
    ],
  );
  const effectiveAllocationId = selectedAllocationId ?? defaultAllocationId;
  const allocation =
    allocations.find(({ id }) => id === effectiveAllocationId) ??
    allocations[0];

  if (!allocation) {
    return (
      <EmptyText section>
        {isForcedPhotometry
          ? "No forced photometry allocation available."
          : "No follow-up allocation available."}
      </EmptyText>
    );
  }
  if (!allGroups.length || !telescopeList.length || !instrumentList.length) {
    return <CircularProgress color="secondary" />;
  }

  const instrumentParams = instrumentFormParams[allocation.instrument_id];
  const getRequestOptionLabel = (option: any) =>
    allocationLabel(option, instrumentList, telescopeList, allGroups);

  const requestSelect = (
    <SearchableValueSelect
      id={
        isForcedPhotometry
          ? "forcedPhotometryAllocationSelect"
          : "followupRequestAllocationSelect"
      }
      label="Allocation"
      options={allocations}
      getOptionLabel={getRequestOptionLabel}
      value={allocation.id}
      onChange={(value) => {
        setSelectedAllocationId(value);
        setSelectedGroupIds(null);
        setPurpose("");
      }}
      renderOptionContent={(option) => (
        <>
          {getRequestOptionLabel(option)}
          {!isSomeActiveRangeOrNoRange(option.validity_ranges) && (
            <Tooltip
              title={
                instrumentFormParams[option.instrument_id]?.externalFollowupForm
                  ? "This allocation is currently inactive."
                  : "This allocation is currently inactive. You can still submit requests for valid future dates."
              }
              arrow
            >
              <Typography
                component="span"
                sx={{ fontStyle: "italic", color: "grey" }}
              >
                {" (inactive)"}
              </Typography>
            </Tooltip>
          )}
        </>
      )}
      disableClearable
      fullWidth
    />
  );
  const matchingWarning = (
    <MatchingSourceWarning
      matches={associatedRequests
        .filter(
          (request) =>
            request.allocation?.instrument_id === allocation.instrument_id,
        )
        .map((request) => ({
          ...request,
          text: `already has a ${request.status} request on ${
            request.allocation.instrument?.name
          }, ${dayjs.utc(`${request.created_at}Z`).fromNow()}${
            request.requester ? ` by ${request.requester.username}` : ""
          }.`,
        }))}
    />
  );

  const externalForm = instrumentParams.externalFollowupForm;
  if (canRequestVla && externalForm?.type === "vla_rubin") {
    return (
      <Box
        sx={{ display: "flex", flexDirection: "column", gap: 1, pt: 2, mb: 2 }}
      >
        {requestSelect}
        {matchingWarning}
        <AwaitingWarning items={awaiting} />
        {isSomeActiveRangeOrNoRange(allocation.validity_ranges) ? (
          <VlaFollowupButton alert={vlaRubinAlert} formUrl={externalForm.url} />
        ) : (
          <Typography variant="body2" color="text.secondary">
            This allocation is currently inactive.
          </Typography>
        )}
      </Box>
    );
  }

  const groupIds = selectedGroupIds ?? defaultGroupIds(allocation);
  const {
    uiSchema,
    methodsImplemented,
    [schemaKey]: baseSchema,
  } = instrumentParams;
  const showPurposeSelect =
    !isForcedPhotometry && baseSchema?.properties?.purpose == null;

  const submitFollowupRequest = async (formData: any) => {
    setIsSubmitting(true);
    const { data, error }: any = await submitFollowupRequestMutation({
      obj_id,
      allocation_id: allocation.id,
      target_group_ids: groupIds,
      ...(showPurposeSelect && { purpose: purpose || null }),
      payload: isForcedPhotometry
        ? { ...formData, request_type: "forced_photometry" }
        : formData,
    });
    if (!error) {
      setPurpose("");
      dispatch(
        data?.request_status?.startsWith("rejected")
          ? showNotification("Request has been rejected.", "warning")
          : showNotification("Request successfully submitted."),
      );
    }
    setIsSubmitting(false);
  };

  const handleSubmit = ({ formData }: { formData?: any }) => {
    if (methodsImplemented.delete) submitFollowupRequest(formData);
    else setRequestToConfirm(formData);
  };

  const validate = (formData: any, errors: any) => {
    const ranges = allocation.validity_ranges;
    const parsedStart = formData?.start_date
      ? parseUtcDate(formData.start_date)
      : null;
    const parsedEnd = formData?.end_date
      ? parseUtcDate(formData.end_date)
      : null;
    if (
      (parsedStart && parsedEnd && parsedStart > parsedEnd) ||
      (!parsedStart &&
        !parsedEnd &&
        formData?.start_date &&
        formData?.end_date &&
        formData.start_date > formData.end_date)
    ) {
      errors.start_date?.addError("Start Date must come before End Date");
    }
    const startDate = parsedStart ?? new Date();
    if (!isSomeActiveRangeOrNoRange(ranges, startDate)) {
      if (formData?.start_date) {
        errors.start_date?.addError(
          "Start Date must be within an active allocation range",
        );
      } else {
        errors.__errors.push(
          "Current date must be within an active allocation range",
        );
      }
    }
    if (parsedEnd && !isSomeActiveRangeOrNoRange(ranges, parsedEnd)) {
      errors.end_date?.addError(
        "End Date must be within an active allocation range",
      );
    }
    return errors;
  };

  let schema = baseSchema;
  const { start_date, end_date } = baseSchema?.properties ?? {};
  if (start_date?.default && end_date?.default) {
    const now = Date.now();
    const [start, end] = isForcedPhotometry
      ? [now - 30 * DAY_MS, now]
      : [
          now,
          now +
            dayjs.utc(end_date.default).valueOf() -
            dayjs.utc(start_date.default).valueOf(),
        ];
    const toDefault = (date: number, format?: string) =>
      !isForcedPhotometry && format === "date"
        ? utcString(date).slice(0, 10)
        : utcString(date);
    schema = {
      ...baseSchema,
      properties: {
        ...baseSchema.properties,
        start_date: {
          ...start_date,
          default: toDefault(start, start_date.format),
        },
        end_date: { ...end_date, default: toDefault(end, end_date.format) },
      },
    };
  }

  return (
    <Box
      sx={{ display: "flex", flexDirection: "column", gap: 1, pt: 2, mb: 2 }}
    >
      {requestSelect}
      {matchingWarning}
      <AwaitingWarning items={awaiting} />
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          gap: 1,
          alignItems: "flex-start",
          justifyContent: "space-between",
        }}
      >
        <GroupShareSelect
          groupList={allGroups}
          setGroupIDs={setSelectedGroupIds}
          groupIDs={groupIds}
        />
        {showPurposeSelect && (
          <FormControl size="small" sx={{ minWidth: 160 }}>
            <InputLabel id="followupRequestPurposeLabel">Purpose</InputLabel>
            <Select
              labelId="followupRequestPurposeLabel"
              label="Purpose"
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
              data-testid="followupRequestPurposeSelect"
            >
              <MenuItem value="">None</MenuItem>
              {ASSIGNMENT_PURPOSES.map(({ value, label }) => (
                <MenuItem value={value} key={value}>
                  {label}
                </MenuItem>
              ))}
            </Select>
            {purpose === "classification" && (
              <FormHelperText>
                Withdrawn once the source is classified
              </FormHelperText>
            )}
          </FormControl>
        )}
        <Tooltip
          title={
            allocation.validity_ranges?.length
              ? allocation.validity_ranges.map((range: any) => (
                  <Typography
                    key={range.start_date}
                    color={rangeIsActive(range) ? "lightgreen" : "default"}
                  >
                    {`${utcString(range.start_date)} - ${utcString(
                      range.end_date,
                    )}`}
                  </Typography>
                ))
              : "No validity ranges defined for this allocation."
          }
          slotProps={{ tooltip: { sx: { maxWidth: 340 } } }}
        >
          <Chip
            label="Validity Ranges"
            size="small"
            icon={<HelpOutlineIcon />}
            sx={{ mt: 1 }}
          />
        </Tooltip>
      </Box>
      <Box
        data-testid={
          isForcedPhotometry
            ? "forced-photometry-form"
            : "followup-request-form"
        }
        sx={formGridSx}
      >
        {/* Remount per allocation so formData doesn't leak across instruments. */}
        <Form
          key={`${allocation.id}-${requestType}`}
          schema={schema}
          validator={validator}
          uiSchema={uiSchema}
          templates={followupTemplates}
          fields={localeSafeFields}
          experimental_defaultFormStateBehavior={defaultFormStateBehavior}
          customValidate={validate}
          onSubmit={handleSubmit}
          disabled={isSubmitting}
        />
      </Box>
      {isSubmitting && <CircularProgress />}
      <Dialog
        open={requestToConfirm !== null}
        onClose={() => setRequestToConfirm(null)}
        maxWidth="sm"
      >
        <DialogTitle>Are you sure you want to submit this request?</DialogTitle>
        <DialogContent>
          {`This instrument's API does not implement a delete method, so you
            will not be able to delete this request once it is submitted.`}
        </DialogContent>
        <DialogActions>
          <Button
            onClick={() => {
              submitFollowupRequest(requestToConfirm);
              setRequestToConfirm(null);
            }}
          >
            Confirm
          </Button>
          <Button onClick={() => setRequestToConfirm(null)}>Cancel</Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
};

export default FollowupRequestForm;
