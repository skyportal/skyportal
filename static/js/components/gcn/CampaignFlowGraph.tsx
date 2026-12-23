import Box from "@mui/material/Box";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import type { Campaign } from "../../ducks/campaign";

type CampaignStep = Campaign["steps"][number];

const PHASE_LABELS: Record<string, string> = {
  prompt: "Prompt (0–1h)",
  search: "Search (1–24h)",
  characterization: "Characterization (1–14d)",
};

const NODE_W = 236;
const NODE_H = 76;
const COL_PAD_X = 16;
const COL_TOP = 38;
const COL_PAD_BOTTOM = 16;
const COL_GAP = 44;
const ROW_GAP = 22;
const GUTTER_W = 28;
const LEGEND_H = 30;
const MARGIN_X = 12;
const MARGIN_TOP = 8;
const MARGIN_BOTTOM = 12;

const fmtMin = (minutes: number): string => {
  if (minutes === 0) return "T0";
  if (minutes < 60) return `T0+${minutes}m`;
  const hours = minutes / 60;
  if (hours < 48) return `T0+${Number(hours.toFixed(1))}h`;
  return `T0+${Number((hours / 24).toFixed(1))}d`;
};

const truncate = (text: string, limit: number): string =>
  text.length <= limit ? text : `${text.slice(0, limit - 1)}…`;

const statePalette = (state: string, qualityState: string | null) => {
  if (state === "observed") {
    if (qualityState === "fail") {
      return {
        fill: "#fef2f2",
        stroke: "#dc2626",
        badgeBg: "#fee2e2",
        badgeFg: "#991b1b",
      };
    }
    if (qualityState === "warn") {
      return {
        fill: "#fffbeb",
        stroke: "#d97706",
        badgeBg: "#fef3c7",
        badgeFg: "#92400e",
      };
    }
    return {
      fill: "#f0fdf4",
      stroke: "#16a34a",
      badgeBg: "#dcfce7",
      badgeFg: "#166534",
    };
  }
  if (state === "awaiting_approval") {
    return {
      fill: "#f5f3ff",
      stroke: "#7c3aed",
      badgeBg: "#ede9fe",
      badgeFg: "#5b21b6",
    };
  }
  if (["queued", "sending", "planned", "planning"].includes(state)) {
    return {
      fill: "#eff6ff",
      stroke: "#2563eb",
      badgeBg: "#dbeafe",
      badgeFg: "#1e40af",
    };
  }
  if (["failed", "expired", "review_send", "review_cancel"].includes(state)) {
    return {
      fill: "#fef2f2",
      stroke: "#dc2626",
      badgeBg: "#fee2e2",
      badgeFg: "#991b1b",
    };
  }
  if (["skipped", "canceled", "canceling"].includes(state)) {
    return {
      fill: "#f9fafb",
      stroke: "#9ca3af",
      badgeBg: "#e5e7eb",
      badgeFg: "#4b5563",
    };
  }
  return {
    fill: "#f8fafc",
    stroke: "#64748b",
    badgeBg: "#e2e8f0",
    badgeFg: "#334155",
  };
};

interface CampaignFlowGraphProps {
  campaignId: number;
  steps: CampaignStep[];
  selectedStepKey?: string | null;
  onSelectStep?: (stepKey: string) => void;
}

const CampaignFlowGraph = ({
  campaignId,
  steps,
  selectedStepKey,
  onSelectStep,
}: CampaignFlowGraphProps) => {
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  if (!steps.length) {
    return null;
  }

  const phaseOrder: string[] = [];
  const byPhase: Record<string, CampaignStep[]> = {};
  for (const step of steps) {
    const phase = step.phase || "other";
    if (!byPhase[phase]) {
      phaseOrder.push(phase);
      byPhase[phase] = [];
    }
    byPhase[phase].push(step);
  }

  const colW = NODE_W + 2 * COL_PAD_X + GUTTER_W;
  const maxRows = Math.max(...phaseOrder.map((p) => (byPhase[p] ?? []).length));
  const colH =
    COL_TOP +
    maxRows * NODE_H +
    Math.max(0, maxRows - 1) * ROW_GAP +
    COL_PAD_BOTTOM;
  const totalW =
    2 * MARGIN_X +
    phaseOrder.length * colW +
    Math.max(0, phaseOrder.length - 1) * COL_GAP;
  const totalH = MARGIN_TOP + LEGEND_H + colH + MARGIN_BOTTOM;
  const phaseTop = MARGIN_TOP + LEGEND_H;
  const prefix = `camp_flow_${campaignId}`;

  const positions: Record<
    string,
    { colIdx: number; rowIdx: number; x: number; y: number }
  > = {};

  phaseOrder.forEach((phase, colIdx) => {
    const colX = MARGIN_X + colIdx * (colW + COL_GAP);
    (byPhase[phase] ?? []).forEach((step, rowIdx) => {
      positions[step.key] = {
        colIdx,
        rowIdx,
        x: colX + COL_PAD_X,
        y: phaseTop + COL_TOP + rowIdx * (NODE_H + ROW_GAP),
      };
    });
  });

  const edges: {
    id: string;
    d: string;
    color: string;
    dash: string | undefined;
    marker: string;
  }[] = [];

  let sameColArcs = 0;
  for (const step of steps) {
    const dst = positions[step.key];
    if (!dst) continue;
    const specs: {
      srcKey: string | null;
      kind: string;
      color: string;
      dash?: string;
      marker: string;
    }[] = [
      {
        srcKey: step.start_after,
        kind: "after",
        color: "#1d4ed8",
        marker: `url(#${prefix}_arr_after)`,
      },
      {
        srcKey: step.fallback_for,
        kind: "fallback",
        color: "#d97706",
        dash: "5,3",
        marker: `url(#${prefix}_arr_fallback)`,
      },
      {
        srcKey: step.cancel_if_observed,
        kind: "cancel",
        color: "#dc2626",
        dash: "2,3",
        marker: `url(#${prefix}_arr_cancel)`,
      },
    ];

    for (const spec of specs) {
      const src = spec.srcKey ? positions[spec.srcKey] : undefined;
      if (!src) continue;
      let d: string;
      if (src.colIdx === dst.colIdx) {
        sameColArcs += 1;
        const arcX = src.x + NODE_W + 12 + (sameColArcs % 3) * 8;
        const y1 = src.y + NODE_H * 0.65;
        const y2 = dst.y + NODE_H * 0.35;
        d = `M ${src.x + NODE_W} ${y1} C ${arcX} ${y1}, ${arcX} ${y2}, ${dst.x + NODE_W + 2} ${y2}`;
      } else {
        const x1 = src.x + NODE_W;
        const y1 = src.y + NODE_H / 2;
        const x2 = dst.x - 2;
        const y2 = dst.y + NODE_H / 2;
        const midX = (x1 + x2) / 2;
        d = `M ${x1} ${y1} C ${midX} ${y1}, ${midX} ${y2}, ${x2} ${y2}`;
      }
      edges.push({
        id: `${spec.srcKey}-${spec.kind}-${step.key}`,
        d,
        color: spec.color,
        dash: spec.dash,
        marker: spec.marker,
      });
    }
  }

  const colBg = isDark ? "#1e293b" : "#f8fafc";
  const colBorder = isDark ? "#334155" : "#e2e8f0";
  const colHeader = isDark ? "#cbd5e1" : "#475569";
  const legendText = isDark ? "#cbd5e1" : "#334155";
  const ly = MARGIN_TOP + 14;

  return (
    <Box
      sx={{
        overflowX: "auto",
        border: 1,
        borderColor: "divider",
        borderRadius: 1.5,
        p: 1,
        bgcolor: isDark ? "background.default" : "#ffffff",
      }}
    >
      <Typography
        variant="caption"
        color="text.secondary"
        sx={{ display: "block", mb: 0.5 }}
      >
        Live workflow graph (click a step to highlight its details below)
      </Typography>
      <svg
        viewBox={`0 0 ${totalW} ${totalH}`}
        width={totalW}
        height={totalH}
        role="img"
        aria-label={`Workflow diagram for campaign ${campaignId}`}
        style={{
          maxWidth: "100%",
          height: "auto",
          display: "block",
          fontFamily: "system-ui, -apple-system, sans-serif",
        }}
      >
        <defs>
          <marker
            id={`${prefix}_arr_after`}
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#1d4ed8" />
          </marker>
          <marker
            id={`${prefix}_arr_fallback`}
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path d="M 0 1 L 10 5 L 0 9 z" fill="#d97706" />
          </marker>
          <marker
            id={`${prefix}_arr_cancel`}
            viewBox="0 0 10 10"
            refX="8"
            refY="5"
            markerWidth="6"
            markerHeight="6"
            orient="auto-start-reverse"
          >
            <path
              d="M 1 1 L 9 9 M 9 1 L 1 9"
              stroke="#dc2626"
              strokeWidth="2"
              fill="none"
            />
          </marker>
        </defs>

        <line
          x1={MARGIN_X}
          y1={ly}
          x2={MARGIN_X + 24}
          y2={ly}
          stroke="#1d4ed8"
          strokeWidth={2}
          markerEnd={`url(#${prefix}_arr_after)`}
        />
        <text x={MARGIN_X + 30} y={ly + 4} fontSize={11} fill={legendText}>
          start after
        </text>
        <line
          x1={MARGIN_X + 100}
          y1={ly}
          x2={MARGIN_X + 124}
          y2={ly}
          stroke="#d97706"
          strokeWidth={2}
          strokeDasharray="5,3"
          markerEnd={`url(#${prefix}_arr_fallback)`}
        />
        <text x={MARGIN_X + 130} y={ly + 4} fontSize={11} fill={legendText}>
          fallback for
        </text>
        <line
          x1={MARGIN_X + 206}
          y1={ly}
          x2={MARGIN_X + 230}
          y2={ly}
          stroke="#dc2626"
          strokeWidth={2}
          strokeDasharray="2,3"
          markerEnd={`url(#${prefix}_arr_cancel)`}
        />
        <text x={MARGIN_X + 236} y={ly + 4} fontSize={11} fill={legendText}>
          cancel if observed
        </text>

        {phaseOrder.map((phase, colIdx) => {
          const colX = MARGIN_X + colIdx * (colW + COL_GAP);
          const label =
            PHASE_LABELS[phase] ||
            phase.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase());
          return (
            <g key={phase}>
              <rect
                x={colX}
                y={phaseTop}
                width={colW}
                height={colH}
                rx={10}
                fill={colBg}
                stroke={colBorder}
                strokeWidth={1}
              />
              <text
                x={colX + COL_PAD_X}
                y={phaseTop + 23}
                fontSize={12}
                fontWeight={700}
                fill={colHeader}
              >
                {label}
              </text>
            </g>
          );
        })}

        {steps.map((step) => {
          const pos = positions[step.key];
          if (!pos) return null;
          const palette = statePalette(step.state, step.quality_state);
          const stateText = step.state.replaceAll("_", " ");
          const badgeW = Math.min(114, Math.max(48, stateText.length * 6 + 14));
          const badgeX = pos.x + NODE_W - badgeW - 8;
          const fac = step.instrument_name || `Alloc ${step.allocation_id}`;
          const kind =
            step.request_kind === "followup" ? "Follow-up" : "Obs plan";
          const metaBits = [
            `${fmtMin(step.start_minute)}–${fmtMin(step.end_minute)}`,
          ];
          if (step.quality_state) {
            metaBits.push(`QA:${step.quality_state}`);
          } else if (step.require_quality_check) {
            metaBits.push("QA gate");
          }
          if (step.require_approval) {
            metaBits.push("approval");
          }
          if (step.auto_send) {
            metaBits.push("auto");
          }
          const isSelected = selectedStepKey === step.key;
          const tooltip = [
            `${step.key} (${stateText})`,
            `${fac} · ${kind}`,
            `Window: ${fmtMin(step.start_minute)}–${fmtMin(step.end_minute)}`,
            step.start_after ? `Starts after: ${step.start_after}` : null,
            step.fallback_for ? `Fallback for: ${step.fallback_for}` : null,
            step.cancel_if_observed
              ? `Cancels if observed: ${step.cancel_if_observed}`
              : null,
            step.message ? `Note: ${step.message}` : null,
          ]
            .filter(Boolean)
            .join("\n");

          return (
            <g
              key={step.key}
              onClick={() => onSelectStep?.(step.key)}
              style={{ cursor: onSelectStep ? "pointer" : "default" }}
            >
              <title>{tooltip}</title>
              <rect
                x={pos.x}
                y={pos.y}
                width={NODE_W}
                height={NODE_H}
                rx={8}
                fill={palette.fill}
                stroke={isSelected ? "#0f172a" : palette.stroke}
                strokeWidth={isSelected ? 2.6 : 1.6}
              />
              <text
                x={pos.x + 10}
                y={pos.y + 22}
                fontSize={12}
                fontWeight={700}
                fill="#0f172a"
              >
                {truncate(step.key, 18)}
              </text>
              <rect
                x={badgeX}
                y={pos.y + 9}
                width={badgeW}
                height={18}
                rx={9}
                fill={palette.badgeBg}
              />
              <text
                x={badgeX + badgeW / 2}
                y={pos.y + 21}
                textAnchor="middle"
                fontSize={10}
                fontWeight={600}
                fill={palette.badgeFg}
              >
                {truncate(stateText, 18)}
              </text>
              <text x={pos.x + 10} y={pos.y + 44} fontSize={11} fill="#334155">
                {truncate(`${fac} · ${kind}`, 30)}
              </text>
              <text
                x={pos.x + 10}
                y={pos.y + 62}
                fontSize={10.5}
                fill="#64748b"
              >
                {truncate(metaBits.join(" · "), 32)}
              </text>
            </g>
          );
        })}

        {edges.map((edge) => (
          <path
            key={edge.id}
            d={edge.d}
            fill="none"
            stroke={edge.color}
            strokeWidth={1.8}
            strokeDasharray={edge.dash}
            markerEnd={edge.marker}
          />
        ))}
      </svg>
    </Box>
  );
};

export default CampaignFlowGraph;
