import { ReactNode, useEffect, useMemo, useState } from "react";
import { showNotification } from "baselayer/components/Notifications";

import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";

import { useAppDispatch } from "../../../types/hooks";
import Button from "../../Button";
import ClassificationSelect from "../../classification/ClassificationSelect";
import { SelectLabelWithChips } from "../../SelectWithChips";
import DeliveryChannels from "../../notifications/DeliveryChannels";
import NotificationCard from "../../notifications/NotificationCard";
import PreferenceOption, {
  PreferenceOptions,
} from "../../notifications/PreferenceOption";
import NotificationGcnEvent from "./NotificationGcnEvent";
import GcnTagsSelect from "../../gcn/GcnTagsSelect";
import { useGetFiltersQuery } from "../../../ducks/filter";
import { useGetGroupsQuery } from "../../../ducks/groups";
import { useNotificationTarget } from "../../notifications/target";
import { useGetAllocationsApiClassnameQuery } from "../../../ducks/allocations";
import {
  type NotificationOutcome,
  useDeleteCampaignPlanSubscriptionMutation,
  useGetCampaignPlanSubscriptionsQuery,
  useUpdateCampaignPlanSubscriptionMutation,
} from "../../../ducks/campaign";
import { useGetConfigQuery } from "../../../ducks/config";

interface Option {
  id: number;
  label: string;
}

const byLabel = (a: Option, b: Option) =>
  a.label.toLowerCase() < b.label.toLowerCase() ? -1 : 1;

const allocationOption = (allocation: any): Option => ({
  id: allocation?.id,
  label: `${allocation.instrument?.name} [${allocation?.pi}]`,
});

const readableBy = (groupIds: number[] | null, rows: any[] | undefined) =>
  (rows ?? []).filter(
    (row: any) => !groupIds || groupIds.includes(row.group_id),
  );

const toggleOption = (setter: (value: Option[]) => void) => (event: any) => {
  const selected: Option[] = [];
  event.target.value.forEach((item: Option) => {
    const index = selected.findIndex((s) => s?.id === item?.id);
    if (index === -1) {
      selected.push(item);
    } else {
      selected.splice(index, 1);
    }
  });
  setter(selected);
};

const Fields = ({ children }: { children: ReactNode }) => (
  <Box
    sx={{
      display: "flex",
      flexWrap: "wrap",
      alignItems: "center",
      gap: 1.5,
      "& .MuiFormControl-root": { minWidth: "14rem", flex: "1 1 14rem" },
    }}
  >
    {children}
  </Box>
);

const SourcesOptions = () => {
  const dispatch = useAppDispatch();
  const { profile, updateUserPreferences, groupIds } = useNotificationTarget();
  const prefs = (profile?.preferences["notifications"]?.sources as any) ?? {};
  const allGroups = useGetGroupsQuery().data?.userAccessible;
  const groups = useMemo(
    () =>
      (allGroups ?? []).filter(
        (group: any) => !groupIds || groupIds.includes(group.id),
      ),
    [allGroups, groupIds],
  );
  const { data: allAllocations } = useGetAllocationsApiClassnameQuery();
  const allocations = useMemo(
    () => readableBy(groupIds, allAllocations),
    [allAllocations, groupIds],
  );
  const [classifications, setClassifications] = useState<any[]>(
    prefs.classifications || [],
  );
  const [selectedGroups, setSelectedGroups] = useState<Option[]>([]);
  const [selectedAllocations, setSelectedAllocations] = useState<Option[]>([]);

  const groupOptions = [...groups]
    .map((group: any) => ({ id: group?.id, label: group?.name }))
    .sort(byLabel);
  const allocationOptions = (allocations || [])
    .map(allocationOption)
    .sort(byLabel);

  useEffect(() => {
    if (selectedGroups.length === 0 && groups.length > 0) {
      setClassifications(prefs.classifications || []);
      setSelectedGroups(
        (prefs.groups || [])
          .map((id: number) => groupOptions.find((group) => group.id === id))
          .filter(Boolean),
      );
    }
  }, [prefs, groups]);

  useEffect(() => {
    if (selectedAllocations.length === 0 && allocations.length > 0) {
      setSelectedAllocations(
        (prefs.allocations || [])
          .map((id: number) =>
            allocations.find((allocation: any) => allocation.id === id),
          )
          .filter(Boolean)
          .map(allocationOption),
      );
    }
  }, [prefs, allocations]);

  const save = () => {
    updateUserPreferences({
      notifications: {
        sources: {
          classifications: [...new Set(classifications)],
          groups: [...new Set(selectedGroups.map((group) => group.id))],
          allocations: [
            ...new Set(selectedAllocations.map((allocation) => allocation.id)),
          ],
        },
      },
    });
    dispatch(showNotification("Sources classifications updated"));
  };

  return (
    <>
      <Fields>
        <ClassificationSelect
          selectedClassifications={classifications}
          setSelectedClassifications={setClassifications}
        />
        {groupOptions.length > 0 && (
          <>
            <SelectLabelWithChips
              label="Groups (optional)"
              id="groups-select"
              initValue={selectedGroups}
              onChange={toggleOption(setSelectedGroups)}
              options={groupOptions}
            />
            <SelectLabelWithChips
              label="Allocations (optional)"
              id="allocations-select"
              initValue={selectedAllocations}
              onChange={toggleOption(setSelectedAllocations)}
              options={allocationOptions}
            />
          </>
        )}
        <Button secondary onClick={save} data-testid="addShortcutButton">
          Update
        </Button>
      </Fields>
      <PreferenceOptions>
        <PreferenceOption
          type="sources"
          field="new_spectra"
          title="New spectra"
          text="Also when a source in these groups gets a new spectrum."
        />
      </PreferenceOptions>
    </>
  );
};

const ExtractionOptions = () => {
  const { profile, updateUserPreferences } = useNotificationTarget();
  const saved =
    (profile?.preferences["notifications"]?.gcn_extractions as any)
      ?.classifications ?? [];
  const [classes, setClasses] = useState<string[]>(saved);

  useEffect(() => {
    setClasses(saved);
  }, [saved.join(",")]);

  return (
    <Fields>
      <ClassificationSelect
        selectedClassifications={classes}
        setSelectedClassifications={setClasses}
      />
      <Button
        secondary
        onClick={() =>
          updateUserPreferences({
            notifications: {
              gcn_extractions: { classifications: [...new Set(classes)] },
            },
          })
        }
        data-testid="updateExtractionClassesButton"
      >
        Update
      </Button>
    </Fields>
  );
};

const GcnMatchOptions = () => {
  const dispatch = useAppDispatch();
  const { profile, updateUserPreferences, groupIds } = useNotificationTarget();
  const prefs =
    (profile?.preferences["notifications"]?.gcn_matches as any) ?? {};
  const { data: allFilters } = useGetFiltersQuery();
  const filters = useMemo(
    () => readableBy(groupIds, allFilters),
    [allFilters, groupIds],
  );
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const [selectedFilters, setSelectedFilters] = useState<Option[]>([]);
  const [gcnTags, setGcnTags] = useState<string[]>(prefs.gcn_tags || []);

  const filterOptions = filters
    .map((filter: any) => ({
      id: filter.id,
      label: `${filter.name} [${
        groups.find((group: any) => group.id === filter.group_id)?.name ??
        filter.group_id
      }]`,
    }))
    .sort(byLabel);

  useEffect(() => {
    if (selectedFilters.length === 0 && filters.length > 0) {
      setGcnTags(prefs.gcn_tags || []);
      setSelectedFilters(
        (prefs.filters || [])
          .map((id: number) => filterOptions.find((option) => option.id === id))
          .filter(Boolean),
      );
    }
  }, [prefs, filters, groups]);

  const save = () => {
    updateUserPreferences({
      notifications: {
        gcn_matches: {
          filters: [...new Set(selectedFilters.map((filter) => filter.id))],
          gcn_tags: [...new Set(gcnTags)],
        },
      },
    });
    dispatch(showNotification("GCN match preferences updated"));
  };

  return (
    <Fields>
      <SelectLabelWithChips
        label="Filters (optional)"
        id="gcn-match-filters-select"
        initValue={selectedFilters}
        onChange={toggleOption(setSelectedFilters)}
        options={filterOptions}
      />
      <GcnTagsSelect
        title="Event tags (optional)"
        selectedGcnTags={gcnTags}
        setSelectedGcnTags={setGcnTags}
      />
      <Button secondary onClick={save} data-testid="updateGcnMatchesButton">
        Update
      </Button>
    </Fields>
  );
};

const CampaignOptions = () => {
  const dispatch = useAppDispatch();
  const { profile, isSelf } = useNotificationTarget();
  const targetUserId = isSelf ? undefined : profile?.id;
  const { data: plans, isLoading } = useGetCampaignPlanSubscriptionsQuery(
    targetUserId,
    { skip: !profile },
  );
  const [updateSubscription, { isLoading: isSaving }] =
    useUpdateCampaignPlanSubscriptionMutation();
  const [deleteSubscription, { isLoading: isDeleting }] =
    useDeleteCampaignPlanSubscriptionMutation();

  const handleOutcomeChange = async (
    planId: number,
    nextValue: NotificationOutcome | "off" | null,
  ) => {
    if (!nextValue) return;
    if (nextValue === "off") {
      const res = await deleteSubscription(
        targetUserId != null ? { planId, userId: targetUserId } : planId,
      );
      if ("data" in res) {
        dispatch(showNotification("Campaign notification unsubscribed"));
      }
    } else {
      const res = await updateSubscription({
        planId,
        notify_on: nextValue,
        userId: targetUserId,
      });
      if ("data" in res) {
        dispatch(
          showNotification(`Campaign notifications set to ${nextValue}`),
        );
      }
    }
  };

  if (isLoading) {
    return (
      <Typography variant="body2" color="textSecondary">
        Loading coordinated observing plans…
      </Typography>
    );
  }

  if (!plans?.length) {
    return (
      <Typography variant="body2" color="textSecondary">
        No coordinated observing plans are configured in your groups yet.
      </Typography>
    );
  }

  return (
    <Box
      data-testid="campaign-plan-subscriptions"
      sx={{ display: "flex", flexDirection: "column", gap: 1 }}
    >
      <Typography variant="caption" color="textSecondary">
        Choose pass, fail, or both trigger alerts for each plan in your groups:
      </Typography>
      {plans.map((plan) => (
        <Box
          key={plan.plan_id}
          data-testid={`campaign-plan-sub-row-${plan.plan_id}`}
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1,
            padding: "0.5rem 0.75rem",
            border: 1,
            borderColor: "divider",
            borderRadius: 1.5,
            backgroundColor: "background.paper",
          }}
        >
          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 0.75,
            }}
          >
            <Typography variant="body2" sx={{ fontWeight: 600 }}>
              {plan.group_name}
              {plan.plan_key && plan.plan_key !== "default"
                ? ` · ${plan.plan_key}`
                : ""}
            </Typography>
            <Chip
              size="small"
              variant="outlined"
              label={plan.trigger_type.toUpperCase()}
            />
            <Chip
              size="small"
              variant="outlined"
              color={plan.mode === "rehearsal" ? "warning" : "default"}
              label={plan.mode}
            />
            <Chip size="small" variant="outlined" label={`v${plan.version}`} />
            {!plan.enabled && (
              <Chip size="small" variant="outlined" label="disabled" />
            )}
          </Box>
          <ToggleButtonGroup
            size="small"
            exclusive
            value={plan.notify_on || "off"}
            disabled={isSaving || isDeleting}
            onChange={(_event, next) => handleOutcomeChange(plan.plan_id, next)}
            aria-label={`Trigger alert notifications for ${plan.group_name} ${plan.plan_key}`}
            data-testid={`profile-campaign-notify-${plan.plan_id}`}
          >
            <ToggleButton value="off" sx={{ py: 0.25, px: 1 }}>
              Off
            </ToggleButton>
            <ToggleButton value="pass" sx={{ py: 0.25, px: 1 }}>
              Pass
            </ToggleButton>
            <ToggleButton value="fail" sx={{ py: 0.25, px: 1 }}>
              Fail
            </ToggleButton>
            <ToggleButton value="both" sx={{ py: 0.25, px: 1 }}>
              Both
            </ToggleButton>
          </ToggleButtonGroup>
        </Box>
      ))}
    </Box>
  );
};

const FavoriteSourcesOptions = () => {
  const { profile } = useNotificationTarget();
  const prefs =
    (profile?.preferences["notifications"]?.favorite_sources as any) ?? {};
  return (
    <PreferenceOptions>
      <PreferenceOption
        type="favorite_sources"
        field="new_comments"
        title="New comments"
      />
      {prefs.new_comments === true && (
        <PreferenceOption
          type="favorite_sources"
          field="new_bot_comments"
          title="Including bot comments"
        />
      )}
      <PreferenceOption
        type="favorite_sources"
        field="new_spectra"
        title="New spectra"
      />
      <PreferenceOption
        type="favorite_sources"
        field="new_classifications"
        title="New classifications"
      />
      {prefs.new_classifications === true && (
        <PreferenceOption
          type="favorite_sources"
          field="new_ml_classifications"
          title="Including ML classifications"
        />
      )}
    </PreferenceOptions>
  );
};

const NOTIFICATIONS: {
  key: string;
  title: string;
  text: string;
  options?: ReactNode;
}[] = [
  {
    key: "sources",
    title: "Sources",
    text: "When a source gets one of the classifications you pick.",
    options: <SourcesOptions />,
  },
  {
    key: "favorite_sources",
    title: "Favorite sources",
    text: "Activity on the sources in your favorites.",
    options: <FavoriteSourcesOptions />,
  },
  {
    key: "gcn_events",
    title: "GCN events",
    text: "When a GCN event matching one of your profiles gets a new skymap.",
    options: (
      <>
        <PreferenceOptions>
          <PreferenceOption
            type="gcn_events"
            field="new_tags"
            title="New tags"
            text="Also when tags are added to the skymap."
          />
        </PreferenceOptions>
        <NotificationGcnEvent />
      </>
    ),
  },
  {
    key: "gcn_extractions",
    title: "GCN circular extractions",
    text: "When a circular is parsed into a classification. Leave the list empty to hear about all of them.",
    options: <ExtractionOptions />,
  },
  {
    key: "gcn_matches",
    title: "GCN event matches",
    text: "When a filter candidate falls in a GCN event's localization.",
    options: <GcnMatchOptions />,
  },
  {
    key: "analysis_services",
    title: "Analysis services",
    text: "When an analysis you started is done.",
  },
  {
    key: "facility_transactions",
    title: "Follow-up requests",
    text: "Every facility transaction: follow-up requests and observation plans sent out.",
  },
  {
    key: "observation_plans",
    title: "Observation plans",
    text: "Completed observation plans on allocations you administer.",
  },
  {
    key: "campaigns",
    title: "Coordinated observing campaigns",
    text: "When a campaign trigger passes or fails for a GCN event.",
    options: <CampaignOptions />,
  },
  {
    key: "reminders",
    title: "Reminders",
    text: "When your reminders fire.",
    options: (
      <PreferenceOptions>
        <PreferenceOption
          type="reminders"
          field="reminder_on_source"
          title="On sources"
        />
        <PreferenceOption
          type="reminders"
          field="reminder_on_spectra"
          title="On spectra"
        />
        <PreferenceOption
          type="reminders"
          field="reminder_on_gcn"
          title="On GCN events"
        />
        <PreferenceOption
          type="reminders"
          field="reminder_on_shift"
          title="On shifts"
        />
      </PreferenceOptions>
    ),
  },
  {
    key: "mention",
    title: "@ Mentions",
    text: "When someone mentions you in a comment.",
  },
  {
    key: "direct_messages",
    title: "Direct messages",
    text: "When someone writes to you privately.",
  },
  {
    key: "group_discussions",
    title: "Group conversations",
    text: "New messages in the conversations and groups you are part of.",
    options: (
      <PreferenceOptions>
        <PreferenceOption
          type="group_discussions"
          field="mentions_only"
          title="Only when someone mentions me"
          text="Skip the other messages of your group conversations."
        />
      </PreferenceOptions>
    ),
  },
  {
    key: "deployments",
    title: "Deployments",
    text: "Each time a new version is deployed. The history is on the Deployments page.",
  },
];

const NotificationPreferences = () => {
  // The target's own permissions, so an admin editing someone else sees the
  // cards that user can actually receive.
  const { profile } = useNotificationTarget();
  const isAdmin = profile?.permissions?.includes("System admin") === true;
  const { userApplicationsEnabled } = (useGetConfigQuery().data as any) ?? {};
  const decidesApplications =
    userApplicationsEnabled === true &&
    profile?.permissions?.includes("Manage users") === true;
  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
      <DeliveryChannels />
      {NOTIFICATIONS.map(({ key, title, text, options }) => (
        <NotificationCard key={key} type={key} title={title} text={text}>
          {options}
        </NotificationCard>
      ))}
      <NotificationCard
        type="group_admission_request"
        title="Group admission requests"
        text="When someone asks to join a group you administer."
        defaultActive
        defaultChannels={["email"]}
      />
      {(isAdmin || profile?.isGroupAdmin) && (
        <NotificationCard
          type="data_access_request"
          title="Data requests"
          text={
            isAdmin
              ? "As an admin, when anyone asks for data they cannot see. Owners are always told when their data is asked for."
              : "When someone asks for data held by a group you administer. Owners are always told when their data is asked for."
          }
          channels={[]}
        />
      )}
      {decidesApplications && (
        <NotificationCard
          type="user_application"
          title="Account applications"
          text="When someone applies for an account. They are on the Account applications page."
          defaultActive
          defaultChannels={["email"]}
          channels={["email"]}
        />
      )}
      <NotificationCard
        type="feedback"
        title={isAdmin ? "Feedback" : "Feedback by email or Slack"}
        text={
          isAdmin
            ? "As an admin, when someone sends a message, with the count of open ones on the Feedback icon. They are on the Feedback page."
            : "You get an in-app notification when an admin replies to one of your messages."
        }
        channels={["email", "slack"]}
      />
    </Box>
  );
};

export default NotificationPreferences;
