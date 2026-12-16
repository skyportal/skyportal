import { useState } from "react";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";

import { useEditFollowupRequestMutation } from "../../ducks/source";
import { ASSIGNMENT_PURPOSES } from "../observing_run/AssignmentForm";
import { localeSafeFields } from "./LocaleSafeNumberField";

interface EditFollowupRequestDialogProps {
  followupRequest: {
    id: number;
    obj_id: string;
    allocation: { id: number; instrument: { id: number } };
    payload?: Record<string, any>;
    purpose?: string | null;
  };
  instrumentFormParams: Record<string, any>;
  onClose: () => void;
  requestType?: string;
  refresh?: boolean;
}

const EditFollowupRequestDialog = ({
  followupRequest,
  instrumentFormParams,
  onClose,
  requestType = "triggered",
  refresh = false,
}: EditFollowupRequestDialogProps) => {
  const [editFollowupRequestMutation] = useEditFollowupRequestMutation();
  const [purpose, setPurpose] = useState(followupRequest.purpose ?? "");
  const { payload = {} } = followupRequest;
  const formParams =
    instrumentFormParams[followupRequest.allocation.instrument.id];

  const schema = structuredClone(
    requestType === "triggered"
      ? formParams.formSchema
      : formParams.formSchemaForcedPhotometry,
  );
  const showPurposeSelect =
    requestType === "triggered" && schema.properties?.purpose == null;

  const handleSubmit = ({ formData }: { formData?: any }) => {
    editFollowupRequestMutation({
      params: {
        allocation_id: followupRequest.allocation.id,
        obj_id: followupRequest.obj_id,
        payload: formData,
        ...(showPurposeSelect && { purpose: purpose || null }),
        ...(refresh && { refreshRequests: true }),
      },
      requestID: followupRequest.id,
    });
    onClose();
  };
  Object.entries(schema.properties).forEach(
    ([key, property]: [string, any]) => {
      if (payload[key] == null) return;
      property.default =
        property.format === "date"
          ? payload[key].split("T")[0].split(" ")[0]
          : payload[key];
    },
  );
  Object.values(schema.dependencies ?? {}).forEach((dependency: any) =>
    dependency.oneOf.forEach((option: any) =>
      Object.entries(option.properties).forEach(
        ([key, property]: [string, any]) => {
          if (!schema.properties[key] && payload[key] != null)
            property.default = payload[key];
        },
      ),
    ),
  );

  const validate = (formData: any, errors: any) => {
    if (
      formData.start_date &&
      formData.end_date &&
      Date.parse(formData.start_date) > Date.parse(formData.end_date)
    ) {
      errors.start_date.addError("Start Date must come before End Date");
    }
    return errors;
  };

  return (
    <Dialog open onClose={onClose}>
      <DialogTitle>Edit Follow-up Request</DialogTitle>
      <DialogContent>
        {showPurposeSelect && (
          <FormControl size="small" fullWidth sx={{ mt: 1, mb: 2 }}>
            <InputLabel id="editFollowupRequestPurposeLabel">
              Purpose
            </InputLabel>
            <Select
              labelId="editFollowupRequestPurposeLabel"
              label="Purpose"
              value={purpose}
              onChange={(e) => setPurpose(e.target.value)}
            >
              <MenuItem value="">None</MenuItem>
              {ASSIGNMENT_PURPOSES.map(({ value, label }) => (
                <MenuItem value={value} key={value}>
                  {label}
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        )}
        <Form
          schema={schema}
          validator={validator}
          uiSchema={formParams.uiSchema}
          fields={localeSafeFields}
          onSubmit={handleSubmit}
          customValidate={validate}
          liveValidate
        />
      </DialogContent>
    </Dialog>
  );
};

export default EditFollowupRequestDialog;
