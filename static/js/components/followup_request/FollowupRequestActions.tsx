import { useState, type ReactNode } from "react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import CloudDownloadOutlinedIcon from "@mui/icons-material/CloudDownloadOutlined";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import SendOutlinedIcon from "@mui/icons-material/SendOutlined";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import {
  useDeleteFollowupRequestMutation,
  useEditFollowupRequestMutation,
  useLazyGetPhotometryRequestQuery,
} from "../../ducks/source";

const ActionButton = ({
  title,
  color,
  loading = false,
  onClick,
  testId,
  children,
}: {
  title: string;
  color: "primary" | "error" | "success";
  loading?: boolean;
  onClick: () => void;
  testId?: string;
  children: ReactNode;
}) =>
  loading ? (
    <CircularProgress size={18} sx={{ m: "5px" }} />
  ) : (
    <Tooltip title={title}>
      <IconButton
        size="small"
        color={color}
        onClick={onClick}
        data-testid={testId}
      >
        {children}
      </IconButton>
    </Tooltip>
  );

interface FollowupRequestActionsProps {
  request: any;
  methodsImplemented: { get?: boolean; delete?: boolean; submit?: boolean };
  editable: boolean;
  refresh: boolean;
  onEdit: (id: number) => void;
  actions?: "all" | "delete" | "update";
}

const FollowupRequestActions = ({
  request,
  methodsImplemented,
  editable,
  refresh,
  onEdit,
  actions = "all",
}: FollowupRequestActionsProps) => {
  const dispatch = useAppDispatch();
  const [deleteFollowupRequest] = useDeleteFollowupRequestMutation();
  const [editFollowupRequest] = useEditFollowupRequestMutation();
  const [getPhotometryRequest] = useLazyGetPhotometryRequestQuery();
  const [loading, setLoading] = useState<string | null>(null);
  const [hasRetrieved, setHasRetrieved] = useState(false);
  const params = refresh ? { refreshRequests: true } : {};
  const { id, status } = request;
  const isDeleted = status === "deleted";

  const run = async (action: string, callback: () => Promise<unknown>) => {
    setLoading(action);
    await callback();
    setLoading(null);
  };

  const retrieve = async () => {
    const { data, error }: any = await getPhotometryRequest({ id, params });
    if (error) return;
    dispatch(
      data?.request_status?.includes("rejected")
        ? showNotification("Request has been rejected.", "warning")
        : showNotification(
            "Request successfully submitted, please wait for it to be processed.",
            "info",
          ),
    );
    setHasRetrieved(true);
  };

  const canRetrieve =
    methodsImplemented.get &&
    !hasRetrieved &&
    status !== "Photometry committed to database" &&
    (status.startsWith("pending") || status.startsWith("submitted"));

  return (
    <Box sx={{ display: "flex", alignItems: "center" }}>
      {actions !== "update" && methodsImplemented.delete && !isDeleted && (
        <ActionButton
          title="Delete"
          color="error"
          loading={loading === "delete"}
          onClick={() =>
            run("delete", () => deleteFollowupRequest({ id, params }))
          }
          testId={`deleteRequest_${id}`}
        >
          <DeleteOutlinedIcon fontSize="small" />
        </ActionButton>
      )}
      {actions !== "delete" && canRetrieve && (
        <ActionButton
          title="Retrieve"
          color="success"
          loading={loading === "retrieve"}
          onClick={() => run("retrieve", retrieve)}
        >
          <CloudDownloadOutlinedIcon fontSize="small" />
        </ActionButton>
      )}
      {actions !== "delete" &&
        methodsImplemented.submit &&
        status.includes("failed to submit") && (
          <ActionButton
            title="Submit again"
            color="success"
            loading={loading === "submit"}
            onClick={() =>
              run("submit", () =>
                editFollowupRequest({
                  params: {
                    allocation_id: request.allocation.id,
                    obj_id: request.obj_id,
                    payload: request.payload,
                    ...params,
                  },
                  requestID: id,
                }),
              )
            }
          >
            <SendOutlinedIcon fontSize="small" />
          </ActionButton>
        )}
      {actions !== "delete" && editable && !isDeleted && (
        <ActionButton
          title="Edit"
          color="primary"
          onClick={() => onEdit(id)}
          testId={`editRequest_${id}`}
        >
          <EditOutlinedIcon fontSize="small" />
        </ActionButton>
      )}
    </Box>
  );
};

export default FollowupRequestActions;
