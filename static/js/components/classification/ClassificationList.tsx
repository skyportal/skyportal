import { useGetProfileQuery } from "../../ducks/profile";
import { useEffect, useState } from "react";
import DeleteIcon from "@mui/icons-material/Delete";
import Tooltip from "@mui/material/Tooltip";
import Chip from "@mui/material/Chip";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import Typography from "@mui/material/Typography";
import { alpha } from "@mui/material/styles";
import FormControlLabel from "@mui/material/FormControlLabel";
import Switch from "@mui/material/Switch";
import { showNotification } from "baselayer/components/Notifications";

import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import EmptyText from "../EmptyText";
import { formatProbability } from "./ShowClassification";

import { useDeleteClassificationMutation } from "../../ducks/source";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { useGetConfigQuery } from "../../ducks/config";
import { legibleColor } from "../../utils";
import { useAppDispatch } from "../../types/hooks";

dayjs.extend(relativeTime);
dayjs.extend(utc);

interface ClassificationListProps {
  obj: any;
}

const ClassificationList = ({ obj }: ClassificationListProps) => {
  const dispatch = useAppDispatch();
  const { data: taxonomyList = [] } = useGetTaxonomiesQuery();
  const [deleteClassificationMutation] = useDeleteClassificationMutation();
  const { data: userProfile } = useGetProfileQuery();
  // `state.group` (the ambient single-group slice) was removed during the RTK
  // Query migration; this component never fetched a group, so `groupUsers` was
  // only populated incidentally. Preserve the prior (commonly empty) behaviour.
  const groupUsers: any[] | undefined = undefined;
  const { data: config } = useGetConfigQuery() as { data: any };
  const classifications_classes = config?.["classificationsClasses"] as
    Record<string, Record<string, string>> | undefined;
  const currentGroupUser = (groupUsers as any[] | undefined)?.filter(
    (groupUser: any) => groupUser.user_id === userProfile?.id,
  )[0];
  // const acls = useGetProfileQuery().data?.acls;
  let { classifications } = obj;
  const [hideML, setHideML] = useState(false);
  const hideMLPreference = userProfile?.preferences?.["hideMLClassifications"];
  useEffect(() => {
    setHideML(Boolean(hideMLPreference));
  }, [hideMLPreference]);
  useEffect(() => {
    if (
      currentGroupUser?.admin !== undefined &&
      currentGroupUser?.admin !== null
    ) {
      window.localStorage.setItem(
        "CURRENT_GROUP_ADMIN",
        JSON.stringify(currentGroupUser.admin),
      );
    }
  }, [currentGroupUser]);

  const isGroupAdmin = JSON.parse(
    window.localStorage.getItem("CURRENT_GROUP_ADMIN") as string,
  );

  const [dialogOpen, setDialogOpen] = useState(false);
  const [classificationToDelete, setClassificationToDelete] =
    useState<any>(null);
  const openDialog = (id: any) => {
    setDialogOpen(true);
    setClassificationToDelete(id);
  };
  const closeDialog = () => {
    setDialogOpen(false);
    setClassificationToDelete(null);
  };

  const deleteClassification = async () => {
    try {
      await deleteClassificationMutation(classificationToDelete).unwrap();
      dispatch(showNotification("Classification deleted"));
      closeDialog();
    } catch {
      // error notification handled by the baseQuery
    }
  };

  classifications = classifications || [];

  // newest classifications on top reverse sort the classifications by created_at
  // `classifications` is frozen RTK Query data, so copy before sorting in place.
  let sorted_classifications = [...classifications].sort((a: any, b: any) =>
    a.created_at > b.created_at ? -1 : 1,
  );

  if (hideML) {
    // remove ML based classifications
    sorted_classifications = sorted_classifications.filter(
      (classification: any) => classification?.ml === false,
    );
  }

  const renderClassification = (
    {
      id,
      author_name,
      created_at,
      classification,
      probability,
      taxonomy_id,
      groups,
      obj_id,
      edits,
      sync_marker,
    }: any,
    index: number,
  ) => {
    // Marker: "<sender_url>|<author>|<kind>|<local_id>"
    const syncParts: string[] | null =
      sync_marker && sync_marker.split("|").length === 4
        ? sync_marker.split("|")
        : null;
    const fromLinkedObj = obj_id && obj.id && obj_id !== obj.id;
    const taxname =
      taxonomyList.find((t: any) => t.id === taxonomy_id)?.name ??
      "Unknown taxonomy";
    const permission =
      userProfile?.permissions.includes("System admin") ||
      userProfile?.permissions.includes("Manage groups") ||
      isGroupAdmin ||
      userProfile?.username === author_name;
    return (
      <ListItem
        key={`classification_${id}`}
        disableGutters
        sx={{
          alignItems: "flex-start",
          gap: 1,
          px: 1.5,
          py: 0.75,
          borderTop: index > 0 ? 1 : 0,
          borderColor: "divider",
        }}
      >
        <Box sx={{ flex: 1, minWidth: 0 }}>
          <Box
            sx={{
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 0.75,
            }}
          >
            <Typography
              component="span"
              variant="body2"
              sx={{
                fontWeight: 600,
                color: fromLinkedObj ? "text.secondary" : "primary.main",
              }}
            >
              {probability < 0.1 ? `${classification}?` : classification}
            </Typography>
            {fromLinkedObj && (
              <Chip
                label={`From ${obj_id}`}
                size="small"
                variant="outlined"
                component="a"
                href={`/source/${obj_id}`}
                target="_blank"
                rel="noopener noreferrer"
                clickable
                sx={{ height: 20 }}
              />
            )}
          </Box>
          <Tooltip
            title={`Groups: ${groups?.map((group: any) => group.name)?.join(", ")}`}
            placement="bottom-start"
          >
            <Typography
              variant="caption"
              component="div"
              sx={{
                color: "text.secondary",
                "& > span + span::before": { content: '" · "' },
              }}
            >
              {syncParts ? (
                <Tooltip title={`Sync copy from ${syncParts[0]}`}>
                  <span>{`${syncParts[1]} @ ${syncParts[0]}`}</span>
                </Tooltip>
              ) : (
                <span>{author_name}</span>
              )}
              <span>{dayjs().to(dayjs.utc(`${created_at}Z`))}</span>
              <span>{taxname}</span>
              {edits?.length > 0 && (
                <Tooltip
                  title={
                    <div>
                      {edits.map((edit: any) => (
                        <div key={`edit_${edit.id}`}>
                          {`${edit.editor_name}: ${
                            edit.old_probability ?? "none"
                          } → ${edit.new_probability ?? "none"}, ${dayjs().to(
                            dayjs.utc(`${edit.created_at}Z`),
                          )}`}
                        </div>
                      ))}
                    </div>
                  }
                >
                  <span>edited</span>
                </Tooltip>
              )}
            </Typography>
          </Tooltip>
        </Box>
        <Typography
          component="span"
          variant="body2"
          sx={{
            mt: "5px",
            px: 0.75,
            borderRadius: 1,
            lineHeight: "20px",
            fontWeight: 600,
            fontVariantNumeric: "tabular-nums",
            color: (theme) =>
              theme.palette.mode === "dark" ? "text.primary" : "primary.dark",
            bgcolor: (theme) => alpha(theme.palette.primary.main, 0.1),
          }}
        >
          {formatProbability(probability)}
        </Typography>
        <Box sx={{ width: 30, flexShrink: 0 }}>
          {permission && (
            <Tooltip title="Delete">
              <IconButton
                size="small"
                name={`deleteClassificationButton${id}`}
                onClick={() => openDialog(id)}
                sx={{
                  color: "text.secondary",
                  transition: "color 150ms, background-color 150ms",
                  "&:hover": {
                    color: "error.main",
                    bgcolor: (theme) => alpha(theme.palette.error.main, 0.08),
                  },
                }}
              >
                <DeleteIcon fontSize="small" />
              </IconButton>
            </Tooltip>
          )}
        </Box>
      </ListItem>
    );
  };

  const hasML = classifications.some((c: any) => c.ml);
  const grouped: Record<string, any[]> = hasML ? { Human: [] } : {};
  sorted_classifications.forEach((c: any) => {
    const key = c.origin || (c.ml ? "ML" : "Human");
    (grouped[key] = grouped[key] || []).push(c);
  });
  const groupNames = Object.keys(grouped).sort((a, b) =>
    a === "Human" ? -1 : b === "Human" ? 1 : a.localeCompare(b),
  );

  return (
    <Box sx={{ display: "flex", flexDirection: "column", gap: 1 }}>
      {groupNames.length === 0 ? (
        <EmptyText>No classification yet.</EmptyText>
      ) : (
        <Box
          sx={{
            maxHeight: 420,
            overflowY: "auto",
            display: "flex",
            flexDirection: "column",
            gap: 1,
          }}
        >
          {groupNames.map((name) => (
            <Box
              key={`origin_${name}`}
              sx={{
                border: 1,
                borderColor: (theme) => alpha(theme.palette.primary.main, 0.2),
                borderRadius: 1.5,
                overflow: "hidden",
                flexShrink: 0,
              }}
            >
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 1,
                  px: 1.5,
                  minHeight: 34,
                  bgcolor: (theme) => alpha(theme.palette.primary.main, 0.08),
                }}
              >
                <Typography
                  variant="body2"
                  sx={{
                    fontWeight: 600,
                    color: (theme) => {
                      const color = classifications_classes?.["origin"]?.[name];
                      return color
                        ? legibleColor(
                            color,
                            theme.palette.mode === "dark",
                            0.4,
                          )
                        : theme.palette.text.primary;
                    },
                  }}
                >
                  {name === "Human" ? "Added by users" : name}
                </Typography>
                {name === "Human" && hasML && (
                  <FormControlLabel
                    label="Show ML"
                    labelPlacement="start"
                    sx={{
                      mr: -0.5,
                      "& .MuiFormControlLabel-label": {
                        typography: "caption",
                        color: "text.secondary",
                      },
                    }}
                    control={
                      <Switch
                        size="small"
                        checked={!hideML}
                        onChange={(event) => setHideML(!event.target.checked)}
                      />
                    }
                  />
                )}
                {grouped[name]?.some((c: any) => c.ml) && (
                  <Typography variant="caption" sx={{ color: "primary.main" }}>
                    ML classifier
                  </Typography>
                )}
              </Box>
              {grouped[name]?.length ? (
                <List dense disablePadding>
                  {grouped[name]?.map((c: any, index: number) =>
                    renderClassification(c, index),
                  )}
                </List>
              ) : (
                <EmptyText sx={{ py: 2 }}>No classification yet.</EmptyText>
              )}
            </Box>
          ))}
        </Box>
      )}
      <ConfirmDeletionDialog
        deleteFunction={deleteClassification}
        dialogOpen={dialogOpen}
        closeDialog={closeDialog}
        resourceName="classification"
      />
    </Box>
  );
};

export default ClassificationList;
