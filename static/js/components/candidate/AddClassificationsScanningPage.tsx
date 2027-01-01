import { useEffect, useState } from "react";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import { showNotification } from "baselayer/components/Notifications";
import AddIcon from "@mui/icons-material/Add";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import Box from "@mui/material/Box";
import ClassificationSelect from "../classification/ClassificationSelect";
import { useAppDispatch } from "../../types/hooks";
import { useAddClassificationMutation } from "../../ducks/source";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import { allowedClasses } from "../classification/ClassificationForm";
import Button from "../Button";
import { useHasPermission } from "../../ducks/profile";

interface AddClassificationsScanningPageProps {
  obj_id: string;
}

const AddClassificationsScanningPage = ({
  obj_id,
}: AddClassificationsScanningPageProps) => {
  const canClassify = useHasPermission("Classify");
  const [dialogOpen, setDialogOpen] = useState(false);
  const [selectedClassifications, setSelectedClassifications] = useState<
    string[]
  >([]);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const dispatch = useAppDispatch();
  const [addClassification] = useAddClassificationMutation();
  const { data: taxonomyList } = useGetTaxonomiesQuery();

  useEffect(() => {
    setSelectedClassifications([]);
    setDialogOpen(false);
  }, [obj_id]);

  if (!canClassify) return null;

  const handleClose = () => {
    if (isSubmitting) return;
    setSelectedClassifications([]);
    setDialogOpen(false);
  };

  const onSubmit = async () => {
    if (selectedClassifications.length === 0 || isSubmitting) return;
    setIsSubmitting(true);
    try {
      const taxonomyIds = Object.fromEntries(
        (taxonomyList ?? [])
          .filter((taxonomy: any) => taxonomy.isLatest)
          .flatMap((taxonomy) =>
            allowedClasses(taxonomy.hierarchy).map((option) => [
              option.class,
              taxonomy.id,
            ]),
          ),
      );
      const results = await Promise.all(
        selectedClassifications.map(async (classification) => {
          const taxonomyId = taxonomyIds[classification];
          if (taxonomyId == null) {
            dispatch(
              showNotification(
                `No taxonomy found for classification ${classification}`,
                "error",
              ),
            );
            return { classification, ok: false };
          }
          const result = await addClassification({
            taxonomy_id: taxonomyId,
            obj_id,
            classification,
            probability: 1,
          });
          if ("error" in result && result.error) {
            return { classification, ok: false };
          }
          dispatch(showNotification(`Classification ${classification} saved`));
          return { classification, ok: true };
        }),
      );
      const failed = results.filter((r) => !r.ok).map((r) => r.classification);
      if (failed.length === 0) {
        setSelectedClassifications([]);
        setDialogOpen(false);
      } else {
        setSelectedClassifications(failed);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <>
      <Tooltip title="Add Classifications">
        <IconButton
          onClick={() => setDialogOpen(true)}
          data-testid={`addClassificationsButton_${obj_id}`}
        >
          <AddIcon fontSize="small" />
        </IconButton>
      </Tooltip>
      <Dialog open={dialogOpen} onClose={handleClose}>
        <DialogTitle>Add Classifications</DialogTitle>
        <DialogContent>
          <Box sx={{ pt: "0.4rem", mb: "0.8rem" }}>
            <ClassificationSelect
              selectedClassifications={selectedClassifications}
              setSelectedClassifications={setSelectedClassifications}
              showShortcuts
              inDialog
            />
          </Box>
          <Button
            primary
            disabled={selectedClassifications.length === 0 || isSubmitting}
            data-testid="addClassificationsButtonInDialog"
            onClick={onSubmit}
          >
            {isSubmitting ? "Adding…" : "Add Classifications"}
          </Button>
        </DialogContent>
      </Dialog>
    </>
  );
};

export default AddClassificationsScanningPage;
