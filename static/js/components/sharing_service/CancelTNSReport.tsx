import { useState } from "react";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import Button from "../Button";
import ConfirmDeletionDialog from "../ConfirmDeletionDialog";
import { useCancelSharingServiceSubmissionMutation } from "../../ducks/sharingServices";

dayjs.extend(utc);

interface CancelTNSReportProps {
  submissionId: number;
  objId: string;
  sendAfter: string | null;
}

const CancelTNSReport = ({
  submissionId,
  objId,
  sendAfter,
}: CancelTNSReportProps) => {
  const [confirming, setConfirming] = useState(false);
  const [cancelSubmission] = useCancelSharingServiceSubmissionMutation();

  if (!sendAfter || dayjs.utc(sendAfter).isBefore(dayjs())) return null;

  return (
    <>
      <Button
        size="small"
        variant="outlined"
        onClick={() => setConfirming(true)}
      >
        Cancel
      </Button>
      <ConfirmDeletionDialog
        dialogOpen={confirming}
        closeDialog={() => setConfirming(false)}
        deleteFunction={() => {
          setConfirming(false);
          cancelSubmission(submissionId);
        }}
        resourceName="report"
        title={`Cancel the TNS report of ${objId}?`}
        message="It will not be sent to TNS."
      />
    </>
  );
};

export default CancelTNSReport;
