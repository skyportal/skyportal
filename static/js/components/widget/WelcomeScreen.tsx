import { ReactNode, useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonBase from "@mui/material/ButtonBase";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Grow from "@mui/material/Grow";
import Typography from "@mui/material/Typography";
import { alpha, Theme } from "@mui/material/styles";
import CheckCircleIcon from "@mui/icons-material/CheckCircle";
import RadarIcon from "@mui/icons-material/Radar";
import FolderSharedIcon from "@mui/icons-material/FolderShared";
import HourglassTopIcon from "@mui/icons-material/HourglassTop";
import GroupsIcon from "@mui/icons-material/Groups";

import {
  useGetProfileQuery,
  useHasPermission,
  useUpdateUserPreferencesMutation,
} from "../../ducks/profile";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetConfigQuery } from "../../ducks/config";
import { useLazyGetFiltersQuery } from "../../ducks/filter";
import { useFetchSourcesQuery } from "../../ducks/sources";
import { useRequestGroupAdmissionMutation } from "../../ducks/groupAdmissionRequests";
import SearchableValueSelect from "../SearchableValueSelect";

const CARD_SX = (theme: Theme) => ({
  display: "flex",
  flexDirection: "column" as const,
  alignItems: "stretch",
  justifyContent: "flex-start",
  textAlign: "left" as const,
  gap: 1.5,
  p: 2.5,
  borderRadius: 3,
  border: 1,
  borderColor: "divider",
  bgcolor: theme.palette.mode === "light" ? "common.white" : "background.paper",
  color: "text.primary",
  boxShadow: "0 1px 2px rgba(16, 24, 40, 0.05)",
  transition: "transform 150ms, border-color 150ms, box-shadow 150ms",
});

const PRIMARY_BUTTON_SX = {
  px: 3,
  py: 1.25,
  borderRadius: 2,
  fontWeight: 700,
  textTransform: "none",
  boxShadow: "none",
};

const COLUMN_SX = {
  width: "100%",
  maxWidth: 1200,
  mx: "auto",
  px: { xs: 2.5, md: 6 },
};

const TEXT_BUTTON_SX = { color: "text.secondary", textTransform: "none" };

const GRID_SX = {
  display: "grid",
  gridTemplateColumns: "repeat(auto-fill, minmax(min(300px, 100%), 1fr))",
  gap: 2,
};

const GroupHeader = ({ group }: { group: any }) => {
  const hue = (group.id * 67) % 360;
  return (
    <Box sx={{ display: "flex", alignItems: "center", gap: 1.5, minWidth: 0 }}>
      <Box
        sx={{
          flexShrink: 0,
          width: 44,
          height: 44,
          borderRadius: 2,
          display: "grid",
          placeItems: "center",
          fontWeight: 700,
          fontSize: "0.9rem",
          color: "common.white",
          background: `linear-gradient(135deg, hsl(${hue} 70% 60%), hsl(${(hue + 50) % 360} 70% 42%))`,
        }}
      >
        {(
          group.nickname ||
          (group.name.includes(" ")
            ? group.name
                .split(/\s+/)
                .map((word: string) => word[0])
                .join("")
            : group.name)
        )
          .slice(0, 3)
          .toUpperCase()}
      </Box>
      <Box sx={{ minWidth: 0 }}>
        <Typography
          variant="h6"
          noWrap
          sx={{ fontWeight: 600, lineHeight: 1.2 }}
        >
          {group.name}
        </Typography>
        {group.nickname && (
          <Typography variant="caption" sx={{ color: "text.secondary" }}>
            {group.nickname}
          </Typography>
        )}
      </Box>
    </Box>
  );
};

const Description = ({ text }: { text?: string }) =>
  text ? (
    <Typography
      variant="body2"
      sx={{
        color: "text.secondary",
        display: "-webkit-box",
        WebkitLineClamp: 4,
        WebkitBoxOrient: "vertical",
        overflow: "hidden",
      }}
    >
      {text}
    </Typography>
  ) : null;

const SectionTitle = ({ title, hint }: { title: string; hint: string }) => (
  <>
    <Typography sx={{ fontWeight: 700 }}>{title}</Typography>
    <Typography variant="body2" sx={{ color: "text.secondary", mb: 1.5 }}>
      {hint}
    </Typography>
  </>
);

const JoinedGroupCard = ({
  group,
  filters,
  loading,
  onSources,
}: {
  group: any;
  filters: any[];
  loading: boolean;
  onSources: () => void;
}) => {
  const pending = !group.auto_accept_requests;
  const { data: sources } = useFetchSourcesQuery(
    { group_ids: [group.id], numPerPage: 1 },
    { skip: loading || pending },
  );
  const kind = pending
    ? {
        icon: <HourglassTopIcon />,
        label: "Request sent",
        text: "Pending review by a group admin. Sources and candidates become available once the request is accepted.",
      }
    : filters.length
      ? {
          icon: <RadarIcon />,
          label: "Scans candidates",
          text: `Filter${filters.length > 1 ? "s" : ""}: ${filters
            .map((f) => f.name)
            .join(
              ", ",
            )}. New candidates from the alert stream are available to scan and save as sources.`,
        }
      : {
          icon: <FolderSharedIcon />,
          label: "Shares sources",
          text: "No alert filter: members save, discuss and follow up sources together.",
        };
  return (
    <Box sx={CARD_SX}>
      <GroupHeader group={group} />
      {loading ? (
        <CircularProgress size={20} />
      ) : (
        <>
          <Chip
            icon={kind.icon}
            label={kind.label}
            size="small"
            color={!pending && filters.length ? "primary" : "default"}
            sx={{ alignSelf: "flex-start" }}
          />
          <Description text={group.description} />
          <Typography variant="body2">{kind.text}</Typography>
          {(sources?.totalMatches ?? 0) > 0 && (
            <Button
              size="small"
              sx={{ ...TEXT_BUTTON_SX, alignSelf: "flex-start", mt: "auto" }}
              onClick={onSources}
            >
              View sources
            </Button>
          )}
        </>
      )}
    </Box>
  );
};

const WelcomeScreen = ({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) => {
  const navigate = useNavigate();
  const location = useLocation();
  const { data: profile } = useGetProfileQuery();
  const { data: groups } = useGetGroupsQuery();
  const { data: config } = useGetConfigQuery();
  const [fetchFilters, { data: filters }] = useLazyGetFiltersQuery();
  const canCreateGroup = useHasPermission("Upload data");
  const [updatePreferences] = useUpdateUserPreferencesMutation();
  const [requestGroupAdmission] = useRequestGroupAdmissionMutation();
  const [selected, setSelected] = useState<number[]>([]);
  const [joined, setJoined] = useState<any[] | null>(null);
  const [joining, setJoining] = useState(false);
  const [shown, setShown] = useState<boolean | null>(null);

  const requested =
    (location.state as { tour?: string } | null)?.tour === "welcome";
  useEffect(() => {
    if (requested) {
      setShown(true);
      navigate(location.pathname, { replace: true });
    }
  }, [requested, navigate, location.pathname]);

  const isSysadmin = (profile?.permissions ?? []).includes("System admin");
  const memberGroupIds = new Set((groups?.user ?? []).map((g) => g.id));
  const userStreamIds = new Set((profile?.streams ?? []).map((s) => s.id));
  const requestedGroupIds = new Set(
    (profile?.groupAdmissionRequests ?? [])
      .filter((r) => r.status !== "accepted")
      .map((r) => r.group_id),
  );
  const available = ((groups?.all as any[] | null) ?? []).filter(
    (g) =>
      !g.private &&
      !g.single_user_group &&
      !memberGroupIds.has(g.id) &&
      !requestedGroupIds.has(g.id) &&
      (isSysadmin ||
        (g.streams ?? []).every((s: any) => userStreamIds.has(s.id))),
  );
  const openGroups = available.filter((g) => g.auto_accept_requests);
  const requestableGroups = available.filter((g) => !g.auto_accept_requests);
  const picked = available.filter((g) => selected.includes(g.id));

  const prefs = profile?.preferences ?? {};
  const inAGroup = (groups?.user ?? []).some(
    (g: any) => !g.single_user_group && g.name !== config?.["publicGroupName"],
  );
  const open =
    shown ??
    (joined !== null ||
      (Boolean(profile) &&
        !profile?.is_anonymous &&
        Boolean(groups) &&
        Boolean(config) &&
        !prefs["welcomeDone"] &&
        !prefs["onboardingDismissed"] &&
        !inAGroup &&
        available.length > 0));

  const finish = (to?: string, state?: object) => {
    setShown(false);
    setJoined(null);
    setSelected([]);
    updatePreferences({ welcomeDone: true });
    if (to) navigate(to, { state });
  };

  const join = async () => {
    setJoining(true);
    setJoined(picked);
    const results = await Promise.all(
      picked.map((g) =>
        requestGroupAdmission({ userID: profile!.id, groupID: g.id }),
      ),
    );
    await fetchFilters();
    const ok = picked.filter((_, i) => !results[i]!.error);
    setJoined(ok.length ? ok : null);
    setJoining(false);
  };

  const groupFilters = (groupId: number) =>
    ((filters as any[] | undefined) ?? []).filter(
      (f) => f.group_id === groupId,
    );
  const scanningIds = (joined ?? [])
    .filter((g) => groupFilters(g.id).length > 0)
    .map((g) => g.id);

  if (!open) return children;

  return (
    <Box
      sx={(theme) => ({
        minHeight: "calc(100vh - 4rem)",
        display: "flex",
        flexDirection: "column",
        backgroundImage: `radial-gradient(ellipse at 50% -10%, ${alpha(theme.palette.primary.main, 0.14)}, transparent 60%)`,
      })}
    >
      <Box sx={{ ...COLUMN_SX, flex: 1, pt: { xs: 4, md: 7 } }}>
        <Typography
          variant="overline"
          component="div"
          sx={{
            color: "primary.main",
            letterSpacing: "0.15em",
            fontWeight: 600,
          }}
        >
          {joined ? "Groups joined" : `Welcome to ${title}`}
        </Typography>
        <Typography
          component="h1"
          sx={{
            fontSize: { xs: "2.25rem", md: "3.5rem" },
            fontWeight: 800,
            letterSpacing: "-0.02em",
            lineHeight: 1.1,
            color: "text.primary",
          }}
        >
          {joined ? "Next steps" : "What's your science?"}
        </Typography>
        <Typography
          sx={{
            mt: 1.5,
            mb: 5,
            maxWidth: 640,
            color: "text.secondary",
            fontSize: "1.05rem",
          }}
        >
          {joined
            ? "What each group does and where its work happens."
            : "Each group shares its sources, its candidates to scan and its members. Groups can be joined or left at any time."}
        </Typography>

        {joined ? (
          <Box sx={{ ...GRID_SX, pb: 4 }}>
            {joined.map((group, i) => (
              <Grow in key={group.id} timeout={300 + 100 * i}>
                <Box sx={{ display: "grid" }}>
                  <JoinedGroupCard
                    group={group}
                    filters={groupFilters(group.id)}
                    loading={joining}
                    onSources={() => finish(`/group_sources/${group.id}`)}
                  />
                </Box>
              </Grow>
            ))}
          </Box>
        ) : (
          <>
            {openGroups.length > 0 && (
              <Box sx={{ mb: 4 }}>
                <SectionTitle
                  title="Open groups"
                  hint="Immediate access to sources and candidates."
                />
                <Box sx={GRID_SX}>
                  {openGroups.map((group, i) => {
                    const isPicked = selected.includes(group.id);
                    return (
                      <Grow in key={group.id} timeout={300 + 80 * i}>
                        <ButtonBase
                          aria-pressed={isPicked}
                          onClick={() =>
                            setSelected(
                              isPicked
                                ? selected.filter((id) => id !== group.id)
                                : [...selected, group.id],
                            )
                          }
                          sx={(theme) => {
                            const primary = theme.palette.primary.main;
                            const shadow = isPicked
                              ? `0 0 0 1px ${primary}, 0 8px 24px ${alpha(primary, 0.18)}`
                              : "0 8px 24px rgba(16, 24, 40, 0.08)";
                            return {
                              ...CARD_SX(theme),
                              ...(isPicked && {
                                borderColor: "primary.main",
                                boxShadow: shadow,
                              }),
                              "&:hover": {
                                transform: "translateY(-2px)",
                                boxShadow: shadow,
                              },
                            };
                          }}
                        >
                          <Box
                            sx={{
                              display: "flex",
                              alignItems: "flex-start",
                              gap: 1,
                            }}
                          >
                            <Box sx={{ flex: 1, minWidth: 0 }}>
                              <GroupHeader group={group} />
                            </Box>
                            <CheckCircleIcon
                              color="primary"
                              sx={{
                                opacity: isPicked ? 1 : 0,
                                transition: "opacity 150ms",
                              }}
                            />
                          </Box>
                          <Description text={group.description} />
                          {group.streams?.length > 0 && (
                            <Box
                              sx={{
                                display: "flex",
                                flexWrap: "wrap",
                                gap: 0.75,
                                mt: "auto",
                              }}
                            >
                              {group.streams.map((stream: any) => (
                                <Chip
                                  key={stream.id}
                                  label={stream.name}
                                  size="small"
                                  variant="outlined"
                                />
                              ))}
                            </Box>
                          )}
                        </ButtonBase>
                      </Grow>
                    );
                  })}
                </Box>
              </Box>
            )}
            {requestableGroups.length > 0 && (
              <Box sx={{ mb: 4, maxWidth: 640 }}>
                <SectionTitle
                  title="Groups on request"
                  hint="A group admin reviews each request."
                />
                <SearchableValueSelect
                  multiple
                  size="medium"
                  placeholder={`Search ${requestableGroups.length} groups`}
                  options={requestableGroups}
                  value={selected}
                  onChange={(ids: number[]) =>
                    setSelected([
                      ...selected.filter((id) =>
                        openGroups.some((g) => g.id === id),
                      ),
                      ...ids,
                    ])
                  }
                  renderOptionContent={(group: any) => (
                    <Box sx={{ minWidth: 0 }}>
                      <Typography>{group.name}</Typography>
                      {group.description && (
                        <Typography
                          variant="caption"
                          noWrap
                          component="div"
                          sx={{ color: "text.secondary" }}
                        >
                          {group.description}
                        </Typography>
                      )}
                    </Box>
                  )}
                  sx={(theme: Theme) => ({
                    "& .MuiOutlinedInput-root": {
                      bgcolor: CARD_SX(theme).bgcolor,
                    },
                  })}
                />
              </Box>
            )}
            <Box sx={{ ...GRID_SX, pb: 4 }}>
              <ButtonBase
                onClick={() => finish("/groups", { tour: "groups" })}
                sx={(theme) => ({
                  ...CARD_SX(theme),
                  borderStyle: "dashed",
                  bgcolor: "transparent",
                  boxShadow: "none",
                  "&:hover": { borderColor: "primary.main" },
                })}
              >
                <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
                  <Box
                    sx={{
                      width: 44,
                      height: 44,
                      borderRadius: 2,
                      display: "grid",
                      placeItems: "center",
                      border: 1,
                      borderColor: "divider",
                      color: "primary.main",
                    }}
                  >
                    <GroupsIcon />
                  </Box>
                  <Typography variant="h6" sx={{ fontWeight: 600 }}>
                    Other groups
                  </Typography>
                </Box>
                <Typography variant="body2" sx={{ color: "text.secondary" }}>
                  {canCreateGroup
                    ? "Browse all groups or create a new one on the groups page."
                    : "Browse all groups on the groups page."}
                </Typography>
              </ButtonBase>
            </Box>
          </>
        )}
      </Box>
      <Box
        sx={{
          position: "sticky",
          bottom: 0,
          py: 3,
          background: (theme) =>
            `linear-gradient(${alpha(theme.palette.background.default, 0)}, ${alpha(theme.palette.background.default, 0.95)} 40%)`,
        }}
      >
        <Box
          sx={{
            ...COLUMN_SX,
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: 2,
          }}
        >
          {joined ? (
            <>
              {scanningIds.length > 0 && (
                <Button sx={TEXT_BUTTON_SX} onClick={() => finish()}>
                  Go to the home page
                </Button>
              )}
              <Button
                variant="contained"
                disabled={joining}
                sx={PRIMARY_BUTTON_SX}
                onClick={() =>
                  finish(
                    scanningIds.length
                      ? `/candidates?groupIDs=${scanningIds.join(",")}`
                      : undefined,
                  )
                }
              >
                {scanningIds.length ? "Start scanning" : "Go to the home page"}
              </Button>
            </>
          ) : (
            <>
              <Button sx={TEXT_BUTTON_SX} onClick={() => finish()}>
                Skip
              </Button>
              <Button
                variant="contained"
                disabled={!picked.length}
                sx={PRIMARY_BUTTON_SX}
                onClick={join}
              >
                {picked.length
                  ? `${picked.every((g) => g.auto_accept_requests) ? "Join" : "Continue with"} ${picked.length} group${picked.length > 1 ? "s" : ""}`
                  : "Select at least one group"}
              </Button>
            </>
          )}
        </Box>
      </Box>
    </Box>
  );
};

export default WelcomeScreen;
