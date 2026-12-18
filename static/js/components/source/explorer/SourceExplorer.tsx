import { Activity, lazy, Suspense, useState } from "react";
import { useSearchParams } from "react-router-dom";

import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tab from "@mui/material/Tab";
import Tabs from "@mui/material/Tabs";
import Typography from "@mui/material/Typography";

import Button from "../../Button";
import Spinner from "../../Spinner";
import {
  useGetProfileQuery,
  useUpdateUserPreferencesMutation,
} from "../../../ducks/profile";
import { useActiveTeam, useGetTeamsQuery } from "../../../ducks/teams";
import {
  EXPLORER_FEATURE,
  explorerView,
  type AnnotationView,
  type ExplorerView,
} from "./sourceExplorerView";

const SourceAnnotationPanel = lazy(() => import("./SourceAnnotationPanel"));
const PhotometryStatistics = lazy(() => import("../../SourceStatistics"));

// Annotations of the active team's sources as a table or scatter plot, and
// photometry statistics for any accessible sources.
const SourceExplorer = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const { data: teams, isLoading: loadingTeams } = useGetTeamsQuery();
  const { isLoading: loadingProfile } = useGetProfileQuery();
  const { activeTeam } = useActiveTeam();
  const [updateUserPreferences] = useUpdateUserPreferencesMutation();
  const [annotationView, setAnnotationView] = useState<AnnotationView>(() =>
    searchParams.get("view") === "plot" ? "plot" : "table",
  );

  const explorerTeams = (teams ?? []).filter((team) =>
    team.features?.includes(EXPLORER_FEATURE),
  );
  const annotations = explorerTeams.length > 0;
  const view = explorerView(searchParams.get("view"), annotations);

  // Photometry statistics mounts on first use and keeps its state afterwards.
  const [photometryOpened, setPhotometryOpened] = useState(false);
  if (view === "photometry" && !photometryOpened) setPhotometryOpened(true);

  if (loadingTeams || loadingProfile) return <Spinner />;

  const showView = (next: ExplorerView) => {
    if (next !== "photometry") setAnnotationView(next);
    setSearchParams((current) => {
      const params = new URLSearchParams(current);
      params.set("view", next);
      return params;
    });
  };

  return (
    <Box sx={{ p: 1 }}>
      <Typography variant="h4" sx={{ px: 1 }}>
        Source Explorer
      </Typography>
      {annotations && (
        <>
          <Tabs
            aria-label="Source Explorer views"
            value={view}
            onChange={(_, next) => showView(next)}
            sx={{ px: 1 }}
          >
            <Tab value="table" label="Table" />
            <Tab value="plot" label="Scatter plot" />
            <Tab value="photometry" label="Photometry statistics" />
          </Tabs>
          <Activity mode={view === "photometry" ? "hidden" : "visible"}>
            {activeTeam?.features?.includes(EXPLORER_FEATURE) ? (
              <Suspense fallback={<Spinner />}>
                <SourceAnnotationPanel
                  key={activeTeam.id}
                  view={view === "photometry" ? annotationView : view}
                  onViewChange={showView}
                />
              </Suspense>
            ) : (
              <Paper sx={{ p: 3, m: 2 }}>
                <Typography variant="body1" sx={{ mb: 2 }}>
                  The table and scatter plot show the sources and annotations of
                  a team&apos;s groups. Choose a team to open them; this also
                  switches the team menu at the top of the page.
                </Typography>
                <Stack
                  direction="row"
                  spacing={1}
                  useFlexGap
                  sx={{ flexWrap: "wrap" }}
                >
                  {explorerTeams.map((team) => (
                    <Button
                      key={team.id}
                      primary
                      onClick={() =>
                        updateUserPreferences({ activeTeam: team.id })
                      }
                    >
                      {team.name}
                    </Button>
                  ))}
                </Stack>
              </Paper>
            )}
          </Activity>
        </>
      )}
      {photometryOpened && (
        <Activity mode={view === "photometry" ? "visible" : "hidden"}>
          <Suspense fallback={<Spinner />}>
            <PhotometryStatistics />
          </Suspense>
        </Activity>
      )}
    </Box>
  );
};

export default SourceExplorer;
