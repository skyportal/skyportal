import { useGetGroupsQuery } from "../../ducks/groups";
import { useEffect, useState } from "react";
import { useAppDispatch } from "../../types/hooks";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import Typography from "@mui/material/Typography";
import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";
import CircularProgress from "@mui/material/CircularProgress";
import Divider from "@mui/material/Divider";
import Box from "@mui/material/Box";

import { showNotification } from "baselayer/components/Notifications";
import GcnNoticeTypesSelect from "../gcn/GcnNoticeTypesSelect";
import GcnTagsSelect from "../gcn/GcnTagsSelect";
import GcnPropertiesSelect from "../gcn/GcnPropertiesSelect";
import LocalizationTagsSelect from "../localization/LocalizationTagsSelect";
import LocalizationPropertiesSelect from "../localization/LocalizationPropertiesSelect";
import PlanPropertiesSelect from "./PlanPropertiesSelect";

import { useSubmitDefaultObservationPlanMutation } from "../../ducks/default_observation_plans";
import { useGetCampaignPlanSubscriptionsQuery } from "../../ducks/campaign";
import { useGetAllocationsApiObsplanQuery } from "../../ducks/allocations";
import {
  useGetInstrumentsQuery,
  useGetInstrumentObsplanFormsQuery,
} from "../../ducks/instruments";
import GroupShareSelect from "../group/GroupShareSelect";
import SearchableValueSelect from "../SearchableValueSelect";

const conversions: Record<string, any> = {
  FAR: {
    backendUnit: "Hz",
    frontendUnit: "Per year",
    BackendToFrontend: (val: any) => parseFloat(val) * (365.25 * 24 * 60 * 60),
    FrontendToBackend: (val: any) => parseFloat(val) / (365.25 * 24 * 60 * 60),
  },
};

const comparators: Record<string, string> = {
  lt: "<",
  le: "<=",
  eq: "=",
  ne: "!=",
  ge: ">=",
  gt: ">",
};

interface NewDefaultObservationPlanProps {
  onClose?: (() => void) | null;
}

const NewDefaultObservationPlan = ({
  onClose = null,
}: NewDefaultObservationPlanProps) => {
  const dispatch = useAppDispatch();
  const [submitDefaultObservationPlan] =
    useSubmitDefaultObservationPlanMutation();
  const [selectedGcnNoticeTypes, setSelectedGcnNoticeTypes] = useState<any[]>(
    [],
  );
  const [selectedExcludedGcnNoticeTypes, setSelectedExcludedGcnNoticeTypes] =
    useState<any[]>([]);
  const [selectedGcnTags, setSelectedGcnTags] = useState<any[]>([]);
  const [selectedGcnProperties, setSelectedGcnProperties] = useState<any[]>([]);
  const [selectedLocalizationTags, setSelectedLocalizationTags] = useState<
    any[]
  >([]);
  const [selectedLocalizationProperties, setSelectedLocalizationProperties] =
    useState<any[]>([]);
  const [selectedPlanProperties, setSelectedPlanProperties] = useState<any[]>(
    [],
  );
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: allocationListApiObsplan = [] } =
    useGetAllocationsApiObsplanQuery();
  const { data: campaignPlans = [] } = useGetCampaignPlanSubscriptionsQuery();
  const allGroups = useGetGroupsQuery().data?.all ?? null;
  const [selectedAllocationId, setSelectedAllocationId] = useState<any>(null);
  const [selectedGroupIds, setSelectedGroupIds] = useState<any[]>([]);
  const [selectedCampaignPlanId, setSelectedCampaignPlanId] = useState<
    number | null
  >(null);

  const { data: instrumentList = [] } = useGetInstrumentsQuery();
  const { data: instrumentObsplanFormParams = {} } =
    useGetInstrumentObsplanFormsQuery();

  useEffect(() => {
    if (allocationListApiObsplan?.length > 0 && !selectedAllocationId) {
      setSelectedAllocationId(allocationListApiObsplan[0]?.["id"]);
      setSelectedGroupIds([allocationListApiObsplan[0]?.["group_id"]]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [allocationListApiObsplan]);

  // need to check both of these conditions as selectedAllocationId is
  // initialized to be null and useEffect is not called on the first
  // render to update it, so it can be null even if allocationListApiObsplan is not
  // empty.
  if (
    !allocationListApiObsplan.length ||
    !selectedAllocationId ||
    !Object.keys(instrumentObsplanFormParams).length
  ) {
    return <h3>No allocations with an observation plan API...</h3>;
  }

  if (!allGroups?.length || !telescopeList.length || !instrumentList.length) {
    return <CircularProgress color="secondary" />;
  }

  const groupLookUp: Record<string, any> = {};
  allGroups?.forEach((group: any) => {
    groupLookUp[group.id] = group;
  });

  const telLookUp: Record<string, any> = {};
  telescopeList?.forEach((tel: any) => {
    telLookUp[tel.id] = tel;
  });

  const allocationLookUp: Record<string, any> = {};
  allocationListApiObsplan?.forEach((allocation: any) => {
    allocationLookUp[allocation.id] = allocation;
  });

  const instLookUp: Record<string, any> = {};
  instrumentList?.forEach((instrumentObj: any) => {
    instLookUp[instrumentObj.id] = instrumentObj;
  });

  const handleSubmit = async ({ formData }: { formData: any }) => {
    const { default_plan_name, auto_send } = formData;
    delete formData.default_plan_name;
    delete formData.auto_send;
    const filters = {
      notice_types: selectedGcnNoticeTypes,
      excluded_notice_types: selectedExcludedGcnNoticeTypes,
      gcn_tags: selectedGcnTags,
      localization_tags: selectedLocalizationTags,
      gcn_properties: selectedGcnProperties,
      localization_properties: selectedLocalizationProperties,
      plan_properties: selectedPlanProperties,
    };
    const hasAnyFilter = Object.values(filters).some(
      (list) => Array.isArray(list) && list.length > 0,
    );
    const json = {
      allocation_id: selectedAllocationId,
      target_group_ids: selectedGroupIds,
      payload: formData,
      default_plan_name,
      auto_send,
      ...(hasAnyFilter || selectedCampaignPlanId === null ? { filters } : {}),
      ...(selectedCampaignPlanId !== null
        ? { campaign_plan_id: selectedCampaignPlanId }
        : {}),
    };

    try {
      await submitDefaultObservationPlan(json).unwrap();
      dispatch(
        showNotification("Successfully created default observation plan"),
      );
      if (typeof onClose === "function") {
        onClose();
      }
    } catch {
      // error notification handled by the baseQuery
    }
  };

  const { formSchema, uiSchema } =
    instrumentObsplanFormParams[
      allocationLookUp[selectedAllocationId].instrument_id
    ];

  // make a copy
  const formSchemaCopy = JSON.parse(JSON.stringify(formSchema));
  formSchemaCopy.properties.default_plan_name = {
    default: "DEFAULT-PLAN-NAME",
    type: "string",
  };
  formSchemaCopy.properties.auto_send = {
    title: "Automatically send to telescope queue?",
    default: false,
    type: "boolean",
  };

  const keys_to_remove = ["start_date", "end_date", "queue_name"];
  keys_to_remove.forEach((key) => {
    if (Object.keys(formSchemaCopy.properties).includes(key)) {
      delete formSchemaCopy.properties[key];
    }
    if (formSchemaCopy.required.includes(key)) {
      formSchemaCopy.required.splice(formSchemaCopy.required.indexOf(key), 1);
    }
  });

  const allocationOptionLabel = (allocation: any) =>
    `${
      telLookUp[instLookUp[allocation.instrument_id].telescope_id].name
    } / ${instLookUp[allocation.instrument_id].name} - ${
      groupLookUp[allocation.group_id].name
    } (PI ${allocation.pi})`;

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: "1rem" }}>
      <SearchableValueSelect
        id="followupRequestAllocationSelect"
        label="Allocation"
        options={allocationListApiObsplan ?? []}
        getOptionLabel={allocationOptionLabel}
        value={selectedAllocationId}
        onChange={setSelectedAllocationId}
        disableClearable
        fullWidth
      />
      <div>
        <GroupShareSelect
          groupList={allGroups}
          setGroupIDs={setSelectedGroupIds}
          groupIDs={selectedGroupIds}
        />
      </div>
      <Box>
        <SearchableValueSelect
          id="defaultObsplanCampaignPlanSelect"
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
          Leave blank for a standalone default plan triggered directly by GCN
          filters. When linked to a campaign plan, this template is gated by
          that campaign&apos;s trigger criteria instead.
        </Typography>
      </Box>
      <Typography variant="h6">Event Filtering</Typography>
      <Box sx={{ display: "flex", gap: "0.2rem" }}>
        <GcnNoticeTypesSelect
          selectedGcnNoticeTypes={selectedGcnNoticeTypes}
          setSelectedGcnNoticeTypes={setSelectedGcnNoticeTypes}
        />
        <GcnNoticeTypesSelect
          selectedGcnNoticeTypes={selectedExcludedGcnNoticeTypes}
          setSelectedGcnNoticeTypes={setSelectedExcludedGcnNoticeTypes}
          label="Excluded Gcn Notice Types"
          id="selectExcludedGcnNoticeTypes"
        />
        <GcnTagsSelect
          selectedGcnTags={selectedGcnTags}
          setSelectedGcnTags={setSelectedGcnTags}
        />
      </Box>
      <GcnPropertiesSelect
        selectedGcnProperties={selectedGcnProperties}
        setSelectedGcnProperties={setSelectedGcnProperties}
        conversions={conversions}
        comparators={comparators}
      />
      <Divider />
      <Typography variant="h6">Localization Filtering</Typography>
      <LocalizationTagsSelect
        selectedLocalizationTags={selectedLocalizationTags}
        setSelectedLocalizationTags={setSelectedLocalizationTags}
      />
      <LocalizationPropertiesSelect
        selectedLocalizationProperties={selectedLocalizationProperties}
        setSelectedLocalizationProperties={setSelectedLocalizationProperties}
        comparators={comparators}
      />
      <Divider />
      <Typography variant="h6">Observation Plan Stats Filtering</Typography>
      <PlanPropertiesSelect
        selectedPlanProperties={selectedPlanProperties}
        setSelectedPlanProperties={setSelectedPlanProperties}
        comparators={comparators}
      />
      <Divider />
      <Typography variant="h6">Observation Plan Parameters</Typography>
      <Form
        data-testid="observationplan-request-form"
        schema={formSchemaCopy as any}
        validator={validator}
        uiSchema={uiSchema}
        onSubmit={handleSubmit as any}
      />
    </Box>
  );
};

export default NewDefaultObservationPlan;
