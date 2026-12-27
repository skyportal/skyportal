import { type ComponentProps, type ReactNode, useState } from "react";

import StyledDataGrid, { DataGridToolbar } from "./StyledDataGrid";

interface CollapsibleDataGridProps {
  title: ReactNode;
  defaultOpen?: boolean;
  toolbar?: ComponentProps<typeof DataGridToolbar>;
  [key: string]: any;
}

const CollapsibleDataGrid = ({
  title,
  defaultOpen = false,
  toolbar,
  ...props
}: CollapsibleDataGridProps) => {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <StyledDataGrid
      autoHeight
      {...props}
      slots={{ toolbar: DataGridToolbar }}
      slotProps={{
        toolbar: { ...toolbar, title, open, onToggle: () => setOpen(!open) },
      }}
      showToolbar
      collapsed={!open}
    />
  );
};

export default CollapsibleDataGrid;
