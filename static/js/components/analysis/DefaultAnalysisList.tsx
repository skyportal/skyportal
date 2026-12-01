import { useState } from "react";
import Table from "@mui/material/Table";
import TableBody from "@mui/material/TableBody";
import TableCell from "@mui/material/TableCell";
import TableHead from "@mui/material/TableHead";
import TableRow from "@mui/material/TableRow";
import IconButton from "@mui/material/IconButton";
import DeleteIcon from "@mui/icons-material/Delete";
import Typography from "@mui/material/Typography";
import CircularProgress from "@mui/material/CircularProgress";
import Divider from "@mui/material/Divider";
import { makeStyles } from "tss-react/mui";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import NewDefaultAnalysis from "./NewDefaultAnalysis";
import { useGetGroupsQuery } from "../../ducks/groups";
import {
  useGetDefaultAnalysesQuery,
  useDeleteDefaultAnalysisMutation,
} from "../../ducks/default_analyses";

const useStyles = makeStyles()(() => ({
  container: { width: "100%", minWidth: "32rem" },
  empty: { margin: "0.5rem 0", fontStyle: "italic" },
  formHeader: { marginTop: "1.5rem" },
}));

// Human-readable conditions of a DefaultAnalysis source_filter.
export const triggerLabels = (
  sourceFilter: any,
  groupName: (id: number) => string = (id) => `group ${id}`,
): string[] => {
  const filter = sourceFilter ?? {};
  const labels: string[] = (filter.classifications ?? []).map(
    (c: any) => `Classified ${c.name} (p ≥ ${c.probability ?? 0})`,
  );
  if (filter.spectrum) {
    labels.push("New spectrum");
    if (filter.group_id !== undefined) {
      labels.push(`Shared with ${groupName(filter.group_id)}`);
    }
  } else if (filter.group_id !== undefined) {
    labels.push(`Saved to ${groupName(filter.group_id)}`);
  }
  if (filter.wavelength_range) {
    const [min, max] = filter.wavelength_range;
    labels.push(`Covers ${min}–${max} Å`);
  }
  if (filter.excluded_group_ids?.length) {
    labels.push(
      `Not from ${filter.excluded_group_ids.map(groupName).join(", ")}`,
    );
  }
  if (filter.gcn_tags?.length) {
    labels.push(`GCN tag ${filter.gcn_tags.join(" or ")}`);
  }
  if (filter.notice_types?.length) {
    labels.push(`Notice ${filter.notice_types.join(" or ")}`);
  }
  return labels.length ? labels : [JSON.stringify(filter)];
};

interface DefaultAnalysisListProps {
  analysisService: any;
  deletePermission?: boolean;
  showForm?: boolean;
}

const DefaultAnalysisList = ({
  analysisService,
  deletePermission = true,
  showForm = true,
}: DefaultAnalysisListProps) => {
  const { classes } = useStyles();
  const dispatch = useAppDispatch();
  const { data: defaultAnalyses, isLoading } = useGetDefaultAnalysesQuery(
    analysisService.id,
  );
  const [deleteDefaultAnalysis] = useDeleteDefaultAnalysisMutation();
  const groups = useGetGroupsQuery().data?.all ?? [];
  const groupName = (id: number) =>
    groups.find((g: any) => g.id === id)?.name ?? `group ${id}`;

  const [toDelete, setToDelete] = useState<number | null>(null);

  const doDelete = () => {
    deleteDefaultAnalysis({
      analysisServiceId: analysisService.id,
      defaultAnalysisId: toDelete as number,
    })
      .unwrap()
      .then(() => {
        dispatch(showNotification("Default analysis deleted"));
        setToDelete(null);
      })
      .catch(() => {});
  };

  return (
    <div className={classes.container}>
      {isLoading ? (
        <CircularProgress size={20} />
      ) : (defaultAnalyses || []).length === 0 ? (
        <Typography className={classes.empty} variant="body2">
          No default analyses configured for this service.
        </Typography>
      ) : (
        <Table size="small">
          <TableHead>
            <TableRow>
              <TableCell>Trigger</TableCell>
              <TableCell>Daily limit</TableCell>
              <TableCell>Groups</TableCell>
              {deletePermission && <TableCell> </TableCell>}
            </TableRow>
          </TableHead>
          <TableBody>
            {(defaultAnalyses || []).map((da: any) => (
              <TableRow key={da.id}>
                <TableCell>
                  {triggerLabels(da.source_filter, groupName).join(", ")}
                </TableCell>
                <TableCell>{da.stats?.daily_limit ?? ""}</TableCell>
                <TableCell>
                  {(da.groups || []).map((g: any) => g.name).join(", ")}
                </TableCell>
                {deletePermission && (
                  <TableCell>
                    <IconButton
                      size="small"
                      onClick={() => setToDelete(da.id)}
                      data-testid={`delete-default-analysis-${da.id}`}
                    >
                      <DeleteIcon fontSize="small" />
                    </IconButton>
                  </TableCell>
                )}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}

      {showForm && (
        <>
          <Divider />
          <Typography className={classes.formHeader} variant="subtitle1">
            New default analysis
          </Typography>
          <NewDefaultAnalysis analysisService={analysisService} />
        </>
      )}

      <ConfirmDeletionDialog
        deleteFunction={doDelete}
        dialogOpen={toDelete !== null}
        closeDialog={() => setToDelete(null)}
        resourceName="default analysis"
      />
    </div>
  );
};

export default DefaultAnalysisList;
