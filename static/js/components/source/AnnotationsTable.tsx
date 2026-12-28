import { type ReactNode, useState } from "react";
import CircularProgress from "@mui/material/CircularProgress";

import { makeStyles } from "tss-react/mui";
import Box from "@mui/material/Box";
import IconButton from "@mui/material/IconButton";
import OpenInFullIcon from "@mui/icons-material/OpenInFull";
import CloseIcon from "@mui/icons-material/Close";
import DeleteIcon from "@mui/icons-material/Delete";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import Typography from "@mui/material/Typography";

import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";
import relativeTime from "dayjs/plugin/relativeTime";

import StyledDataGrid, { DataGridToolbar } from "../StyledDataGrid";
import CollapseToggle from "../analysis/CollapseToggle";
import EmptyText from "../EmptyText";
import { flattenAnnotationData } from "../candidate/annotationValue";
import { getAnnotationValueString } from "../candidate/ScanningPageCandidateAnnotations";

import { useDeleteAnnotationMutation as useDeleteSourceAnnotationMutation } from "../../ducks/source";
import { useDeleteSpectrumAnnotationMutation } from "../../ducks/spectra";

dayjs.extend(relativeTime);
dayjs.extend(utc);

const useStyles = makeStyles()(() => ({
  container: {
    display: "flex",
    flexDirection: "column",
    flex: 1,
    minHeight: 0,
    height: "100%",
    width: "100%",
  },
  dialogContent: {
    padding: 0,
  },
}));

const renderTime = (created_at: any) => dayjs().to(dayjs.utc(`${created_at}Z`));
const renderSpectrumDate = (observed_at: any) => {
  if (observed_at) {
    const dayFraction = (parseFloat(observed_at.substring(11, 13)) / 24) * 10;
    return `${observed_at.substring(0, 10)}.${dayFraction.toFixed(0)}`;
  }
  return "";
};

interface AnnotationsToolbarProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  onExpand?: () => void;
}

const AnnotationsToolbar = ({
  title,
  open,
  onToggle,
  onExpand,
}: AnnotationsToolbarProps) => (
  <DataGridToolbar
    title={title}
    open={open}
    onToggle={onToggle}
    quickFilterTestId="annotations-quick-filter"
  >
    {onExpand && (
      <IconButton name="expand_annotations" onClick={onExpand}>
        <OpenInFullIcon />
      </IconButton>
    )}
  </DataGridToolbar>
);

interface AnnotationsTableProps {
  annotations: any[];
  spectrumAnnotations?: any[];
  canExpand?: boolean;
  title?: string;
  defaultOpen?: boolean;
  children?: ReactNode;
}

const AnnotationsTable = ({
  annotations,
  spectrumAnnotations = [],
  canExpand = true,
  title = "",
  defaultOpen = true,
  children,
}: AnnotationsTableProps) => {
  const { classes } = useStyles();
  const [deleteSourceAnnotation] = useDeleteSourceAnnotationMutation();
  const [deleteSpectrumAnnotation] = useDeleteSpectrumAnnotationMutation();

  const [open, setOpen] = useState(defaultOpen);
  const [openAnnotations, setOpenAnnotations] = useState(false);
  const [isRemoving, setIsRemoving] = useState<any>(null);
  const handleDelete = async (
    id: any,
    spectrum_id: any,
    annotation_id: any,
    type: any,
  ) => {
    setIsRemoving(annotation_id);
    if (type === "source") {
      try {
        await deleteSourceAnnotation({
          sourceID: id,
          annotationID: annotation_id,
        }).unwrap();
      } catch {
        // error notification handled by the baseQuery
      }
    } else if (type === "spectrum") {
      try {
        await deleteSpectrumAnnotation({
          id: spectrum_id,
          annotationID: annotation_id,
        }).unwrap();
      } catch {
        // error notification handled by the baseQuery
      }
    }
    setIsRemoving(null);
  };

  const handleClose = () => {
    setOpenAnnotations(false);
  };

  // `annotations` is frozen RTK Query data: build a new array, `.push` throws.
  const allAnnotations = [...(annotations ?? []), ...spectrumAnnotations];
  const tableData: any[] = [];
  allAnnotations.forEach((annotation: any) => {
    const {
      id,
      obj_id,
      origin,
      data,
      author,
      created_at,
      type,
      spectrum_id = null,
      spectrum_observed_at: observed_at = null,
    } = annotation;
    flattenAnnotationData(data).forEach(([key, value]) => {
      tableData.push({
        __rowid: tableData.length,
        id,
        obj_id,
        origin,
        key,
        value,
        author,
        created_at,
        type,
        spectrum_id,
        observed_at,
      });
    });
  });

  const renderDelete = (params: any) => {
    const annotation = params.row;
    return (
      <div>
        {isRemoving === annotation.id ? (
          <div>
            <CircularProgress />
          </div>
        ) : (
          <div>
            <IconButton
              onClick={() => {
                handleDelete(
                  annotation.obj_id,
                  annotation.spectrum_id,
                  annotation.id,
                  annotation.type,
                );
              }}
              size="small"
              type="submit"
            >
              <DeleteIcon />
            </IconButton>
          </div>
        )}
      </div>
    );
  };

  const columns: any[] = [
    { field: "origin", headerName: "Origin", flex: 1, minWidth: 120 },
    { field: "key", headerName: "Key", flex: 1, minWidth: 120 },
    {
      field: "value",
      headerName: "Value",
      flex: 1,
      minWidth: 120,
      valueFormatter: (value: any) => getAnnotationValueString(value),
    },
    {
      field: "author_username",
      headerName: "Author",
      flex: 1,
      minWidth: 120,
      valueGetter: (_value: any, row: any) => row.author?.username,
    },
    {
      field: "created_at",
      headerName: "Created",
      flex: 1,
      minWidth: 120,
      valueFormatter: (value: any) => renderTime(value),
    },
    {
      field: "delete",
      headerName: " ",
      width: 70,
      sortable: false,
      filterable: false,
      renderCell: renderDelete,
    },
  ];

  if (spectrumAnnotations?.length) {
    columns.splice(1, 0, {
      field: "observed_at",
      headerName: "Spectrum Obs. at",
      flex: 1,
      minWidth: 140,
      // valueGetter, not valueFormatter: the quick filter matches this string.
      valueGetter: (value: any) => renderSpectrumDate(value),
    });
  }

  const aggregatedAcrossObjs =
    new Set(tableData.map((row: any) => row.obj_id)).size > 1;
  if (aggregatedAcrossObjs) {
    columns.splice(1, 0, {
      field: "obj_id",
      headerName: "Source",
      flex: 1,
      minWidth: 120,
      renderCell: (params: any) => (
        <a
          href={`/source/${params.value}`}
          target="_blank"
          rel="noopener noreferrer"
        >
          {params.value}
        </a>
      ),
    });
  }

  if (tableData.length === 0 && canExpand) {
    return (
      <>
        {title && (
          <Typography
            onClick={() => setOpen(!open)}
            sx={{
              px: 2,
              fontSize: "1.25rem",
              lineHeight: "52px",
              cursor: "pointer",
              userSelect: "none",
            }}
          >
            {title}
            <CollapseToggle
              open={open}
              onToggle={() => setOpen(!open)}
              label="table"
            />
          </Typography>
        )}
        {open && (
          <>
            <EmptyText sx={{ py: 3 }}>No annotation yet.</EmptyText>
            {children}
          </>
        )}
      </>
    );
  }

  return (
    <div className={classes.container}>
      <Box sx={{ width: "100%", flex: 1, minHeight: canExpand ? 0 : "78vh" }}>
        <StyledDataGrid
          columns={columns}
          rows={tableData}
          getRowId={(row: any) => row.__rowid}
          initialState={{
            pagination: { paginationModel: { pageSize: canExpand ? 5 : 25 } },
          }}
          pageSizeOptions={[5, 25, 50, 100]}
          slots={{ toolbar: AnnotationsToolbar }}
          slotProps={{
            toolbar: {
              title,
              open,
              onToggle: () => setOpen(!open),
              onExpand: canExpand ? () => setOpenAnnotations(true) : undefined,
            },
          }}
          showToolbar
          collapsed={!open}
        />
      </Box>
      {open && children}
      <div>
        {openAnnotations && (
          <Dialog
            open={openAnnotations}
            onClose={handleClose}
            style={{ height: "100vh" }}
            fullScreen
          >
            <DialogTitle>
              <Typography variant="h6">Annotations</Typography>
              <IconButton
                aria-label="close"
                onClick={handleClose}
                sx={{
                  position: "absolute",
                  right: 8,
                  top: 8,
                  color: (colorTheme: any) => colorTheme.palette.grey[500],
                }}
              >
                <CloseIcon />
              </IconButton>
            </DialogTitle>
            <DialogContent dividers className={classes.dialogContent}>
              <AnnotationsTable
                annotations={annotations}
                spectrumAnnotations={spectrumAnnotations}
                canExpand={false}
              />
            </DialogContent>
          </Dialog>
        )}
      </div>
    </div>
  );
};

export default AnnotationsTable;
