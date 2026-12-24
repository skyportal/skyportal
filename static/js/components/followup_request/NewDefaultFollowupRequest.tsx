import { useState } from "react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import FormControl from "@mui/material/FormControl";
import FormHelperText from "@mui/material/FormHelperText";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Typography from "@mui/material/Typography";
import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";

import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetCampaignPlanSubscriptionsQuery } from "../../ducks/campaign";
import { useSubmitDefaultFollowupRequestMutation } from "../../ducks/default_followup_requests";
import { useGetAllocationsApiClassnameQuery } from "../../ducks/allocations";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import {
  useGetInstrumentsQuery,
  useGetInstrumentFormsQuery,
} from "../../ducks/instruments";
import GroupShareSelect from "../group/GroupShareSelect";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
import SearchableValueSelect from "../SearchableValueSelect";
import { localeSafeFields } from "./LocaleSafeNumberField";
import { allocationLabel } from "../../utils/format";

const REMOVED_KEYS = ["start_date", "end_date", "queue_name"];

const NewDefaultFollowupRequest = () => {
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: allocationListApiClassname = [] } =
    useGetAllocationsApiClassnameQuery();
  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: instrumentFormParams = {} } = useGetInstrumentFormsQuery();
  const allGroups = useGetGroupsQuery().data?.all;
  const { data: campaignPlans = [] } = useGetCampaignPlanSubscriptionsQuery();
  const [submitDefaultFollowupRequest] =
    useSubmitDefaultFollowupRequestMutation();
  const [selectedAllocationId, setSelectedAllocationId] = useState<any>(null);
  const [selectedGroupIds, setSelectedGroupIds] = useState<any[] | null>(null);
  const [selectedCampaignPlanId, setSelectedCampaignPlanId] = useState<
    number | null
  >(null);
  const [purpose, setPurpose] = useState("");

  const allocations = allocationListApiClassname.filter(
    (allocation: any) =>
      instrumentFormParams[allocation.instrument_id]?.formSchema != null &&
      allocation.types.includes("triggered"),
  );
  const allocation =
    allocations.find(({ id }: any) => id === selectedAllocationId) ??
    allocations[0];

  if (!allocation) return <h3>No allocations with an API class...</h3>;
  if (!allGroups?.length || !telescopeList.length || !instrumentList.length) {
    return <CircularProgress color="secondary" />;
  }

  const groupIds = selectedGroupIds ?? [allocations[0]?.group_id];

  const { formSchema, uiSchema } =
    instrumentFormParams[allocation.instrument_id];
  const showPurposeSelect = formSchema?.properties?.purpose == null;

  const handleSubmit = ({ formData }: { formData?: any }) => {
    const { default_followup_name, source_filter, ...payload } = formData;
    const effectiveSourceFilter =
      source_filter !== undefined && String(source_filter).trim() !== ""
        ? source_filter
        : selectedCampaignPlanId !== null
          ? {}
          : source_filter;
    submitDefaultFollowupRequest({
      allocation_id: allocation.id,
      target_group_ids: groupIds,
      ...(showPurposeSelect && { purpose: purpose || null }),
      ...(selectedCampaignPlanId !== null
        ? { campaign_plan_id: selectedCampaignPlanId }
        : {}),
      payload,
      default_followup_name,
      source_filter: effectiveSourceFilter,
    });
  };
  const schema = structuredClone(formSchema);
  schema.properties.default_followup_name = {
    default: "DEFAULT-PLAN-NAME",
    type: "string",
  };
  schema.properties.source_filter = {
    title: "Source filter data (i.e. {'classification': 'microlensing'})",
    type: "string",
  };
  REMOVED_KEYS.forEach((key) => delete schema.properties[key]);
  schema.required = schema.required?.filter(
    (key: string) => !REMOVED_KEYS.includes(key),
  );

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
      <Box>
        <SearchableValueSelect
          id="followupRequestAllocationSelect"
          label="Allocation"
          options={allocations}
          getOptionLabel={(option) =>
            allocationLabel(option, instrumentList, telescopeList, allGroups)
          }
          value={allocation.id}
          onChange={(value) => {
            setSelectedAllocationId(value);
            setPurpose("");
          }}
          disableClearable
          fullWidth
        />
      </Box>
      <GroupShareSelect
        groupList={allGroups}
        setGroupIDs={setSelectedGroupIds}
        groupIDs={groupIds}
      />
      <Box>
        <SearchableValueSelect
          id="defaultFollowupCampaignPlanSelect"
          label="Campaign Plan (optional)"
          options={campaignPlans}
          getOptionLabel={(plan: any) =>
            `${plan.group_name} — ${plan.plan_key} (${plan.trigger_type}/${plan.mode} v${plan.version})`
          }
          getOptionValue={(plan: any) => plan.plan_id}
          value={selectedCampaignPlanId}
          onChange={setSelectedCampaignPlanId}
          fullWidth
        />
        <Typography variant="caption" color="text.secondary">
          Leave blank for a standalone default follow-up request triggered by
          source filters. When linked to a campaign plan, this template is gated
          by that campaign&apos;s steps instead.
        </Typography>
      </Box>
      {showPurposeSelect && (
        <FormControl
          size="small"
          sx={{ minWidth: 160, alignSelf: "flex-start" }}
        >
          <InputLabel id="defaultFollowupPurposeLabel">Purpose</InputLabel>
          <Select
            labelId="defaultFollowupPurposeLabel"
            label="Purpose"
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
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
      <Form
        schema={schema}
        validator={validator}
        uiSchema={uiSchema}
        fields={localeSafeFields}
        onSubmit={handleSubmit}
      />
    </Box>
  );
};

export default NewDefaultFollowupRequest;
