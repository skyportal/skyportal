import { useState, type MouseEvent, type ReactNode } from "react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Tooltip from "@mui/material/Tooltip";
import CloudDownloadOutlinedIcon from "@mui/icons-material/CloudDownloadOutlined";
import DeleteOutlinedIcon from "@mui/icons-material/DeleteOutlined";
import EditOutlinedIcon from "@mui/icons-material/EditOutlined";
import FactCheckOutlinedIcon from "@mui/icons-material/FactCheckOutlined";
import LocalOfferOutlinedIcon from "@mui/icons-material/LocalOfferOutlined";
import SendOutlinedIcon from "@mui/icons-material/SendOutlined";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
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
  onClick: (event: MouseEvent<HTMLElement>) => void;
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

const MANUAL_STATUSES = [
  { label: "Submitted", status: "submitted" },
  { label: "Completed", status: "complete" },
  { label: "Not observed", status: "not observed" },
];

interface FollowupRequestActionsProps {
  request: any;
  methodsImplemented: { get?: boolean; delete?: boolean; submit?: boolean };
  editable: boolean;
  canTagPurpose?: boolean;
  manualStatus?: boolean;
  refresh: boolean;
  onEdit: (id: number) => void;
  actions?: "all" | "delete" | "update";
}

const FollowupRequestActions = ({
  request,
  methodsImplemented,
  editable,
  canTagPurpose = false,
  manualStatus = false,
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
  const [statusAnchor, setStatusAnchor] = useState<HTMLElement | null>(null);
  const [purposeAnchor, setPurposeAnchor] = useState<HTMLElement | null>(null);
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

  const setStatus = (newStatus: string) => {
    setStatusAnchor(null);
    run("status", () =>
      editFollowupRequest({ params: { status: newStatus }, requestID: id }),
    );
  };

  const setPurpose = (newPurpose: string | null) => {
    setPurposeAnchor(null);
    run("purpose", () =>
      editFollowupRequest({
        params: { purpose: newPurpose, ...params },
        requestID: id,
      }),
    );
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
      {actions !== "delete" && manualStatus && !isDeleted && (
        <>
          <ActionButton
            title="Set status"
            color="primary"
            loading={loading === "status"}
            onClick={(event) => setStatusAnchor(event.currentTarget)}
            testId={`setRequestStatus_${id}`}
          >
            <FactCheckOutlinedIcon fontSize="small" />
          </ActionButton>
          <Menu
            anchorEl={statusAnchor}
            open={!!statusAnchor}
            onClose={() => setStatusAnchor(null)}
          >
            {MANUAL_STATUSES.map((option) => (
              <MenuItem
                key={option.status}
                selected={status === option.status}
                onClick={() => setStatus(option.status)}
              >
                {option.label}
              </MenuItem>
            ))}
          </Menu>
        </>
      )}
      {actions !== "delete" && canTagPurpose && !isDeleted && (
        <>
          <ActionButton
            title="Set purpose"
            color="primary"
            loading={loading === "purpose"}
            onClick={(event) => setPurposeAnchor(event.currentTarget)}
            testId={`setRequestPurpose_${id}`}
          >
            <LocalOfferOutlinedIcon fontSize="small" />
          </ActionButton>
          <Menu
            anchorEl={purposeAnchor}
            open={!!purposeAnchor}
            onClose={() => setPurposeAnchor(null)}
          >
            <MenuItem
              selected={!request.purpose}
              onClick={() => setPurpose(null)}
            >
              None
            </MenuItem>
            {ASSIGNMENT_PURPOSES.map(({ value, label }) => (
              <MenuItem
                key={value}
                selected={request.purpose === value}
                onClick={() => setPurpose(value)}
              >
                {label}
              </MenuItem>
            ))}
          </Menu>
        </>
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
