import { useGetProfileQuery } from "../../ducks/profile";
import React, { useEffect, useState } from "react";
import DeleteIcon from "@mui/icons-material/Delete";
import HistoryIcon from "@mui/icons-material/History";
import Tooltip from "@mui/material/Tooltip";
import Chip from "@mui/material/Chip";
import GroupIcon from "@mui/icons-material/Group";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import Divider from "@mui/material/Divider";
import { makeStyles } from "tss-react/mui";
import { useTheme } from "@mui/material/styles";
import FormControlLabel from "@mui/material/FormControlLabel";
import Checkbox from "@mui/material/Checkbox";
import { showNotification } from "baselayer/components/Notifications";

import dayjs from "dayjs";
import relativeTime from "dayjs/plugin/relativeTime";
import utc from "dayjs/plugin/utc";
import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";

import { useDeleteClassificationMutation } from "../../ducks/source";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { useGetConfigQuery } from "../../ducks/config";
import { legibleColor } from "../../utils";
import { useAppDispatch } from "../../types/hooks";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const useStyles = makeStyles()(() => ({
  classification: {
    fontSize: "90%",
    display: "flex",
    flexDirection: "column",
    minHeight: "80px",
    maxHeight: "80px",
    marginBottom: "5px",
    padding: 0,
    alignItems: "start",
    justifyContent: "space-between",
    overflowAnchor: "none",
  },
  classificationHeader: {
    flexGrow: "4",
    flexDirection: "row",
    alignItems: "start",
  },
  classificationTime: {
    flexGrow: "4",
    color: "gray",
    fontSize: "80%",
  },
  classificationMessage: {
    maxWidth: "30em",
  },
  classificationUserDomain: {
    color: "lightgray",
    fontSize: "80%",
    paddingRight: "0.5em",
  },
  wrap: {
    display: "flex",
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "start",
    minHeight: "1.6875rem",
    maxWidth: "30em",
  },
  classificationDelete: {
    height: "2.1875rem",
    paddingTop: "0.5em",
    paddingBottom: "0.5em",
    alignItems: "center",
  },
}));

interface ClassificationListProps {
  obj: any;
}

const ClassificationList = ({ obj }: ClassificationListProps) => {
  const { classes: styles } = useStyles();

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
  const theme = useTheme();
  const dark = theme.palette.mode === "dark";

  const hideMLClassifications =
    useGetProfileQuery().data?.preferences?.["hideMLClassifications"];

  useEffect(() => {
    setHideML(hideMLClassifications);
  }, [hideMLClassifications]);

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

  const textColor = (originColor: string | undefined, isML: any) =>
    legibleColor(
      originColor || (isML ? "#3063ab" : theme.palette.text.primary),
      dark,
      0.4,
    );

  const renderClassification = ({
    id,
    author_name,
    created_at,
    classification,
    probability,
    origin,
    ml,
    taxonomy_id,
    groups,
    obj_id,
    edits,
    sync_marker,
  }: any) => {
    // Marker: "<sender_url>|<author>|<kind>|<local_id>"
    const syncParts: string[] | null =
      sync_marker && sync_marker.split("|").length === 4
        ? sync_marker.split("|")
        : null;
    const authorDisplay = syncParts
      ? `${syncParts[1]} @ ${syncParts[0]}`
      : author_name;
    // Meta-object provenance: when this classification was aggregated from a
    // different underlying source (SuperObj member), show which one.
    const fromLinkedObj = obj_id && obj.id && obj_id !== obj.id;
    let taxname: any = taxonomyList.filter((i: any) => i.id === taxonomy_id);
    if (taxname.length > 0) {
      taxname = taxname[0].name;
    } else {
      taxname = "Unknown taxonomy";
    }
    const permission =
      userProfile?.permissions.includes("System admin") ||
      userProfile?.permissions.includes("Manage groups") ||
      isGroupAdmin ||
      userProfile?.username === author_name;
    return (
      <React.Fragment key={`classification_${id}`}>
        <ListItem className={styles.classification}>
          <div className={styles.classificationHeader}>
            <span className={(styles as any).classificationUser}>
              {syncParts ? (
                <Tooltip title={`Sync copy from ${syncParts[0]}`}>
                  <span>{authorDisplay}</span>
                </Tooltip>
              ) : (
                <span>{authorDisplay}</span>
              )}
            </span>
            &nbsp;
            <span className={styles.classificationTime}>
              {dayjs().to(dayjs.utc(`${created_at}Z`))}
            </span>
            &nbsp;
            <Tooltip
              title={groups?.map((group: any) => group.name)?.join(", ")}
            >
              <GroupIcon
                fontSize="small"
                style={{ paddingTop: "6px", paddingBottom: "0px" }}
              />
            </Tooltip>
            {fromLinkedObj && (
              <Tooltip title={`From linked source ${obj_id}`}>
                <Chip
                  label={obj_id}
                  size="small"
                  variant="outlined"
                  component="a"
                  href={`/source/${obj_id}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  clickable
                  style={{ marginLeft: "0.4em", height: "18px" }}
                />
              </Tooltip>
            )}
          </div>
          <div className={styles.wrap} data-testid={`classificationDiv_${id}`}>
            <div className={styles.classificationMessage}>
              <div
                style={{
                  display: "flex",
                  flexDirection: "row",
                  alignItems: "center",
                }}
              >
                {origin && classifications_classes?.["origin"] ? (
                  <span
                    style={{
                      fontWeight: "bold",
                      fontSize: "120%",
                      color: textColor(
                        classifications_classes["origin"][origin],
                        ml,
                      ),
                      marginRight: "0.1em",
                    }}
                  >
                    {ml ? (
                      <Tooltip title="classification from an ML classifier">
                        <span>
                          {probability < 0.1
                            ? `ML: ${classification}?`
                            : `ML: ${classification}`}
                        </span>
                      </Tooltip>
                    ) : (
                      <span>
                        {probability < 0.1
                          ? `${classification}?`
                          : `${classification}`}
                      </span>
                    )}
                  </span>
                ) : (
                  <span
                    style={{
                      fontWeight: "bold",
                      fontSize: "120%",
                      marginRight: "0.1em",
                      color: textColor(undefined, ml),
                    }}
                  >
                    {ml ? (
                      <Tooltip title="classification from an ML classifier">
                        <span>
                          {probability < 0.1
                            ? `ML: ${classification}?`
                            : `ML: ${classification}`}
                        </span>
                      </Tooltip>
                    ) : (
                      <span>
                        {probability < 0.1
                          ? `${classification}?`
                          : `${classification}`}
                      </span>
                    )}
                  </span>
                )}
                {origin ? (
                  <span>{`(P=${probability}, origin=${origin})`}</span>
                ) : (
                  <span>{`(P=${probability})`}</span>
                )}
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
                    <HistoryIcon
                      fontSize="small"
                      style={{ marginLeft: "0.2em", color: "gray" }}
                    />
                  </Tooltip>
                )}
              </div>
              <div>
                <i>{taxname}</i>
              </div>
            </div>
            <div>
              <Button
                size="small"
                type="button"
                name={`deleteClassificationButton${id}`}
                onClick={() => openDialog(id)}
                disabled={!permission}
                className={styles.classificationDelete}
              >
                <DeleteIcon />
              </Button>
              <ConfirmDeletionDialog
                deleteFunction={deleteClassification}
                dialogOpen={dialogOpen}
                closeDialog={closeDialog}
                resourceName="classification"
              />
            </div>
          </div>
        </ListItem>
        <Divider style={{ height: "1px" }} />
      </React.Fragment>
    );
  };

  // One block per classifier: group by origin (humans first, ML origins after),
  // so each classifier's labels render as their own set.
  const originColors = classifications_classes?.["origin"] || {};
  const grouped: Record<string, any[]> = {};
  sorted_classifications.forEach((c: any) => {
    const key = c.origin || (c.ml ? "ML" : "Human");
    (grouped[key] = grouped[key] || []).push(c);
  });
  const groupNames = Object.keys(grouped).sort((a, b) =>
    a === "Human" ? -1 : b === "Human" ? 1 : a.localeCompare(b),
  );
  const items = groupNames.map((name) => (
    <React.Fragment key={`origin_${name}`}>
      <ListItem sx={{ px: 1, py: 0.25, bgcolor: "action.hover" }}>
        <span
          style={{
            fontWeight: "bold",
            color: textColor(originColors[name], name !== "Human"),
          }}
        >
          {name === "Human" ? "Human classifications" : name}
        </span>
      </ListItem>
      {(grouped[name] ?? []).map((c: any) => renderClassification(c))}
    </React.Fragment>
  ));

  return (
    <div style={{ display: classifications.length > 0 ? "block" : "none" }}>
      <List
        sx={{
          maxHeight: Math.min(
            360,
            parseInt((classifications.length * 85) as any, 10),
          ),
          width: "100%",
          overflowY: "auto",
        }}
      >
        {items}
      </List>
      <FormControlLabel
        label="Hide ML-based?"
        control={
          <Checkbox
            {...({
              color: "primary",
              title: "Hide ML-based?",
              type: "checkbox",
              onChange: (event: any) => setHideML(event.target.checked),
              checked: hideML || false,
            } as any)}
          />
        }
      />
    </div>
  );
};

export default ClassificationList;
