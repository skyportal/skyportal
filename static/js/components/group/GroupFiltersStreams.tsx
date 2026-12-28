import { useState } from "react";
import { Link } from "react-router-dom";
import CheckIcon from "@mui/icons-material/Check";
import CloseIcon from "@mui/icons-material/Close";
import DeleteIcon from "@mui/icons-material/Delete";
import EditIcon from "@mui/icons-material/Edit";
import Box from "@mui/material/Box";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { showNotification } from "baselayer/components/Notifications";

import Button from "../Button";
import SearchableValueSelect from "../SearchableValueSelect";
import ConfirmFilterDeletionDialog from "../filter/ConfirmFilterDeletionDialog";
import NewFilterDialog from "../filter/NewFilterDialog";
import { surveyToken } from "../filter/boom/dialog/ModuleStreams";
import { nameLinkSx } from "../source/EditDialog";

import { useAppDispatch } from "../../types/hooks";
import {
  useDeleteGroupFilterMutation,
  useUpdateFilterMutation,
} from "../../ducks/filter";
import { groupApi } from "../../ducks/group";
import {
  useGetStreamsQuery,
  useAddGroupStreamMutation,
} from "../../ducks/streams";

interface GroupFiltersStreamsProps {
  group: any;
  currentUser: any;
  isAdmin: (...args: any[]) => any;
}

const GroupFiltersStreams = ({
  group,
  currentUser,
  isAdmin,
}: GroupFiltersStreamsProps) => {
  const [filterStreamIds, setFilterStreamIds] = useState<number[] | null>(null);
  const [addStreamOpen, setAddStreamOpen] = useState(false);
  const [newStreamId, setNewStreamId] = useState<number | "">("");
  const [editingFilterId, setEditingFilterId] = useState<number | null>(null);
  const [editNameInput, setEditNameInput] = useState("");
  const [filterToDelete, setFilterToDelete] = useState<any>(null);
  const dispatch = useAppDispatch();
  const { data: streams } = useGetStreamsQuery();
  const [deleteGroupFilter] = useDeleteGroupFilterMutation();
  const [addGroupStream] = useAddGroupStreamMutation();
  const [updateFilter] = useUpdateFilterMutation();

  const canEdit = isAdmin(currentUser);
  const groupStreamIds = group.streams?.map((stream: any) => stream.id) ?? [];
  const streamsBySurvey = new Map<string, any[]>();
  group.streams?.forEach((stream: any) => {
    const survey = surveyToken(stream.name) as string;
    streamsBySurvey.set(survey, [
      ...(streamsBySurvey.get(survey) ?? []),
      stream,
    ]);
  });
  const refreshGroup = () =>
    dispatch(groupApi.util.invalidateTags([{ type: "Group", id: group.id }]));

  const onAddStream = async () => {
    const { error } = await addGroupStream({
      group_id: group.id,
      stream_id: newStreamId,
    });
    if (error) return;
    dispatch(showNotification("Added stream to group"));
    refreshGroup();
    setAddStreamOpen(false);
  };

  const handleDeleteFilter = async () => {
    const { error } = await deleteGroupFilter({ filter_id: filterToDelete.id });
    if (!error) dispatch(showNotification("Deleted filter from group"));
    setFilterToDelete(null);
    refreshGroup();
  };

  const handleSaveRename = async () => {
    const name = editNameInput.trim();
    if (!name) {
      dispatch(showNotification("Filter name cannot be empty.", "error"));
      return;
    }
    const { error } = await updateFilter({ filter_id: editingFilterId!, name });
    if (!error) {
      dispatch(showNotification("Filter name updated."));
      refreshGroup();
    }
    setEditingFilterId(null);
  };

  if (!streams?.length) return null;

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 1.5,
        p: 1.5,
      }}
    >
      <Box
        sx={{ display: "flex", alignItems: "center", gap: 2, minHeight: 40 }}
      >
        <Typography variant="h6">Streams and filters</Typography>
        {canEdit && (
          <Button
            primary
            onClick={() => {
              setNewStreamId("");
              setAddStreamOpen(true);
            }}
            disabled={groupStreamIds.length >= streams.length}
          >
            Add stream
          </Button>
        )}
      </Box>
      {!group.streams?.length && (
        <Typography sx={{ color: "text.secondary" }}>
          No streams yet.
        </Typography>
      )}
      <Box
        sx={{
          columnWidth: "380px",
          columnGap: 1.5,
          "& > *": { breakInside: "avoid", mb: 1.5 },
        }}
      >
        {[...streamsBySurvey].map(([survey, surveyStreams]) => {
          const accessLevels = new Map<number, string[]>(
            surveyStreams.length > 1
              ? surveyStreams.map((stream) => [
                  stream.id,
                  stream.name.slice(survey.length).trim().split("+"),
                ])
              : [],
          );
          const filters = (group.filters ?? [])
            .filter((filter: any) =>
              surveyStreams.some((stream) => stream.id === filter.stream_id),
            )
            .sort((a: any, b: any) => a.name.localeCompare(b.name));
          return (
            <Paper key={survey} variant="outlined">
              <Box
                sx={{
                  display: "flex",
                  alignItems: "center",
                  gap: 1.5,
                  minHeight: 48,
                  pl: 2,
                  pr: 1,
                }}
              >
                <Box
                  sx={{
                    flex: 1,
                    minWidth: 0,
                    display: "flex",
                    flexWrap: "wrap",
                    alignItems: "baseline",
                    columnGap: 1.5,
                    py: 0.5,
                    overflowWrap: "anywhere",
                  }}
                >
                  <Typography sx={{ fontWeight: "bold" }}>
                    {accessLevels.size ? survey : surveyStreams[0].name}
                  </Typography>
                  {accessLevels.size > 0 && (
                    <Tooltip
                      describeChild
                      title={`${survey} data this group can access`}
                    >
                      <Typography
                        variant="body2"
                        sx={{ color: "text.secondary" }}
                      >
                        {[...new Set([...accessLevels.values()].flat())].join(
                          ", ",
                        )}
                      </Typography>
                    </Tooltip>
                  )}
                </Box>
                {canEdit && (
                  <Button
                    size="small"
                    onClick={() =>
                      setFilterStreamIds(
                        surveyStreams.map((stream) => stream.id),
                      )
                    }
                    sx={{ flexShrink: 0 }}
                  >
                    Add filter
                  </Button>
                )}
              </Box>
              {!filters.length && (
                <Typography
                  variant="body2"
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    minHeight: 44,
                    px: 2,
                    borderTop: 1,
                    borderColor: "divider",
                    color: "text.secondary",
                  }}
                >
                  No filters
                </Typography>
              )}
              {filters.map((filter: any) => (
                <Box
                  key={filter.id}
                  sx={{
                    display: "flex",
                    alignItems: "center",
                    gap: 0.5,
                    minHeight: accessLevels.size ? 61 : 44,
                    pl: 2,
                    pr: 1,
                    borderTop: 1,
                    borderColor: "divider",
                    "&:hover": { bgcolor: "action.hover" },
                  }}
                >
                  {editingFilterId === filter.id ? (
                    <>
                      <TextField
                        value={editNameInput}
                        onChange={(e) => setEditNameInput(e.target.value)}
                        variant="standard"
                        slotProps={{
                          htmlInput: { "data-testid": "filter-name-input" },
                        }}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") handleSaveRename();
                          if (e.key === "Escape") setEditingFilterId(null);
                        }}
                        autoFocus
                        sx={{ flex: 1, mr: 1 }}
                      />
                      <Tooltip title="Save">
                        <IconButton
                          size="small"
                          onClick={handleSaveRename}
                          aria-label="save filter name"
                          data-testid="save-filter-name-button"
                        >
                          <CheckIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                      <Tooltip title="Cancel">
                        <IconButton
                          size="small"
                          onClick={() => setEditingFilterId(null)}
                          aria-label="cancel filter rename"
                        >
                          <CloseIcon fontSize="small" />
                        </IconButton>
                      </Tooltip>
                    </>
                  ) : (
                    <>
                      <Box
                        component={Link}
                        to={`/filter/${filter.id}`}
                        sx={[
                          nameLinkSx,
                          {
                            flex: 1,
                            minWidth: 0,
                            py: 1,
                            fontSize: "1rem",
                            fontWeight: 400,
                            overflowWrap: "anywhere",
                          },
                        ]}
                      >
                        {filter.name}
                        {accessLevels.has(filter.stream_id) && (
                          <Tooltip
                            describeChild
                            title={`${survey} data this filter runs on`}
                          >
                            <Typography
                              variant="body2"
                              sx={{
                                color: "text.secondary",
                                width: "fit-content",
                              }}
                            >
                              {accessLevels.get(filter.stream_id)?.join(", ")}
                            </Typography>
                          </Tooltip>
                        )}
                      </Box>
                      {canEdit && (
                        <>
                          <Tooltip title="Rename">
                            <IconButton
                              size="small"
                              onClick={() => {
                                setEditingFilterId(filter.id);
                                setEditNameInput(filter.name);
                              }}
                              aria-label="rename filter"
                              data-testid={`rename-filter-${filter.id}`}
                            >
                              <EditIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                          <Tooltip title="Delete">
                            <IconButton
                              size="small"
                              color="error"
                              onClick={() => setFilterToDelete(filter)}
                              aria-label="delete filter"
                            >
                              <DeleteIcon fontSize="small" />
                            </IconButton>
                          </Tooltip>
                        </>
                      )}
                    </>
                  )}
                </Box>
              ))}
            </Paper>
          );
        })}
      </Box>
      <Dialog
        open={addStreamOpen}
        onClose={() => setAddStreamOpen(false)}
        maxWidth="sm"
        fullWidth
      >
        <DialogTitle>Add stream to group</DialogTitle>
        <DialogContent dividers>
          <SearchableValueSelect
            fullWidth
            size="small"
            id="alert-stream-select-required"
            label="Alert stream"
            options={streams.filter(
              (stream: any) => !groupStreamIds.includes(stream.id),
            )}
            value={newStreamId === "" ? null : newStreamId}
            onChange={(id: number | null) => setNewStreamId(id ?? "")}
          />
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setAddStreamOpen(false)}>Cancel</Button>
          <Button
            primary
            disabled={newStreamId === ""}
            onClick={onAddStream}
            data-testid="add-stream-dialog-submit"
          >
            Add
          </Button>
        </DialogActions>
      </Dialog>
      {filterStreamIds && (
        <NewFilterDialog
          open
          onClose={() => setFilterStreamIds(null)}
          groupId={group.id}
          streamIds={filterStreamIds}
        />
      )}
      <ConfirmFilterDeletionDialog
        filter={filterToDelete}
        closeDialog={() => setFilterToDelete(null)}
        deleteFunction={handleDeleteFilter}
      />
    </Box>
  );
};

export default GroupFiltersStreams;
