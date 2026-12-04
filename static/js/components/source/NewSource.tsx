import { useGetGroupsQuery } from "../../ducks/groups";
import { useState } from "react";
import { useNavigate } from "react-router-dom";
import Form from "@rjsf/mui";
import validator from "@rjsf/validator-ajv8";
import Typography from "@mui/material/Typography";

import { showNotification } from "baselayer/components/Notifications";

import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import { useAppDispatch } from "../../types/hooks";
import GroupShareSelect from "../group/GroupShareSelect";
import {
  useCheckSourceMutation,
  useSaveSourceMutation,
} from "../../ducks/source";
import { dec_to_deg, ra_to_deg } from "../../units";

dayjs.extend(utc);

interface NewSourceProps {
  onClose?: () => void;
}

const NewSource = ({ onClose = () => ({}) }: NewSourceProps) => {
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const [checkSource] = useCheckSourceMutation();
  const [saveSource] = useSaveSourceMutation();
  const groups = useGetGroupsQuery().data?.userAccessible ?? [];
  const [selectedGroupIds, setSelectedGroupIds] = useState<number[]>([]);

  const handleSubmit = async ({ formData }: { formData: any }) => {
    const trimmedOrigin = formData?.origin?.trim();
    const dataToSend: any = {
      ...formData,
      group_ids: selectedGroupIds,
      ra: ra_to_deg(formData?.ra ?? ""),
      dec: dec_to_deg(formData?.dec ?? ""),
    };
    if (trimmedOrigin) {
      dataToSend.origin = trimmedOrigin;
    } else {
      delete dataToSend.origin;
    }
    try {
      const data: any = await checkSource({
        id: dataToSend?.id,
        params: dataToSend,
      }).unwrap();
      if (data?.source_exists) {
        dispatch(showNotification(data.message, "error"));
        return;
      }
      await saveSource(dataToSend).unwrap();
      onClose();
      dispatch(showNotification("Source saved"));
      navigate(`/source/${dataToSend.id}`);
    } catch {
      // error notification handled by the baseQuery
    }
  };

  function validate(formData: any, errors: any) {
    const id = formData?.id || "";
    const ra = formData?.ra || "";
    const dec = formData?.dec || "";

    if (id.includes(" ")) {
      errors.id.addError("IDs are not allowed to have spaces, please fix.");
    } else if (id === "") {
      errors.id.addError("Please enter a source ID.");
    } else if (!selectedGroupIds?.length) {
      errors.__errors.push("Select at least one group.");
    }
    const raDeg = ra_to_deg(ra);
    if (raDeg < 0 || raDeg >= 360) {
      errors.ra.addError("0 <= RA < 360, please fix.");
    }
    const decDeg = dec_to_deg(dec);
    if (decDeg < -90 || decDeg > 90) {
      errors.dec.addError("-90 <= Declination <= 90, please fix.");
    }
    return errors;
  }

  const sourceFormSchema = {
    type: "object",
    properties: {
      id: {
        type: "string",
        title: "object ID",
      },
      ra: {
        type: "string",
        title: "Right Ascension [decimal deg. or HH:MM:SS]",
      },
      dec: {
        type: "string",
        title: "Declination [decimal deg. or DD:MM:SS]",
      },
      origin: {
        type: "string",
        title: "Origin (optional)",
        description:
          "Where this object came from, e.g. Astro-COLIBRI, YSE-PZ, TOM Toolkit, TNS, GCN, ATel",
      },
    },
    required: ["id", "ra", "dec"],
  };

  return (
    <>
      <Typography variant="h6">Add a Source</Typography>
      <GroupShareSelect
        groupList={groups}
        setGroupIDs={setSelectedGroupIds}
        groupIDs={selectedGroupIds}
      />
      <Form
        schema={sourceFormSchema as any}
        validator={validator}
        onSubmit={handleSubmit as any}
        customValidate={validate}
      />
    </>
  );
};

export default NewSource;
