import { Children, ReactElement } from "react";
import { ResponsiveGridLayout } from "react-grid-layout";
import Stack from "@mui/material/Stack";

const HomeGrid = ({ children, ...props }: any) => {
  const { width, breakpoints, layouts, rowHeight, margin } = props;
  const [phone, next] = Object.entries(
    breakpoints as Record<string, number>,
  ).sort((a, b) => a[1] - b[1]);
  if (!phone || !next || width >= next[1]) {
    return <ResponsiveGridLayout {...props}>{children}</ResponsiveGridLayout>;
  }

  const layout = new Map<string, any>(
    (layouts[phone[0]] ?? []).map((item: any) => [item.i, item]),
  );
  const position = (child: ReactElement) => {
    const item = layout.get(String(child.key).replace(/^\.\$/, ""));
    return item ? [item.y, item.x] : [Infinity, 0];
  };
  const widgets = (Children.toArray(children) as ReactElement[]).sort(
    (a, b) => {
      const [ay, ax] = position(a);
      const [by, bx] = position(b);
      return ay - by || ax - bx;
    },
  );

  return (
    <Stack spacing={`${margin[1]}px`} sx={{ p: `${margin[1]}px` }}>
      {widgets.map((widget) => {
        const h = layout.get(String(widget.key).replace(/^\.\$/, ""))?.h ?? 3;
        return (
          <Stack
            key={widget.key}
            sx={{
              maxHeight: h * rowHeight + (h - 1) * margin[1],
              "&& > *, && > * > *": {
                display: "flex",
                flexDirection: "column",
                minHeight: 0,
              },
            }}
          >
            {widget}
          </Stack>
        );
      })}
    </Stack>
  );
};

export default HomeGrid;
