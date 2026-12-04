import { type ReactElement, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import CampaignOutlinedIcon from "@mui/icons-material/CampaignOutlined";
import FilterAltOutlinedIcon from "@mui/icons-material/FilterAltOutlined";
import HubOutlinedIcon from "@mui/icons-material/HubOutlined";
import OpenInNewIcon from "@mui/icons-material/OpenInNew";
import PublicOutlinedIcon from "@mui/icons-material/PublicOutlined";
import StreamOutlinedIcon from "@mui/icons-material/StreamOutlined";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useUpdateSourceMutation } from "../../ducks/source";
import { useGetStreamsQuery } from "../../ducks/streams";
import Button from "../Button";
import EditDialog, { emptyChipSx } from "./EditDialog";
import FieldLabel from "./FieldLabel";
import {
  KNOWN_ORIGIN_SUGGESTIONS,
  classifyOrigin,
  deriveOriginCredits,
  type CandidateFilterRecord,
  type FoundByEntry,
  type OriginCategory,
  type OriginCreditItem,
} from "./originUtils";

const MAX_VISIBLE_CREDITS = 3;

const CATEGORY_ICON: Record<OriginCategory, ReactElement | undefined> = {
  marshal: <HubOutlinedIcon />,
  broker: <FilterAltOutlinedIcon />,
  alert: <CampaignOutlinedIcon />,
  survey: <PublicOutlinedIcon />,
  custom: undefined,
};

interface SourceOriginProps {
  source: {
    id: string;
    origin?: string | null;
    found_by?: FoundByEntry[] | null;
    candidates?: CandidateFilterRecord[] | null;
  };
  readOnly?: boolean;
}

const CreditChip = ({ credit }: { credit: OriginCreditItem }) => {
  const label = credit.filter
    ? `${credit.provider} · ${credit.filter}`
    : credit.provider;
  const icon =
    credit.kind === "broker" ? (
      <FilterAltOutlinedIcon />
    ) : (
      <StreamOutlinedIcon />
    );

  if (credit.url) {
    return (
      <Tooltip
        title={
          credit.filter
            ? `Passed "${credit.filter}" on ${credit.provider} — view on ${credit.provider}`
            : `Found by ${credit.provider} — view on ${credit.provider}`
        }
      >
        <Chip
          size="small"
          variant="outlined"
          color="primary"
          icon={icon}
          deleteIcon={<OpenInNewIcon sx={{ fontSize: "0.9rem !important" }} />}
          onDelete={() => {
            window.open(credit.url as string, "_blank", "noopener,noreferrer");
          }}
          label={label}
          component="a"
          href={credit.url}
          target="_blank"
          rel="noopener noreferrer"
          clickable
          data-testid="sourceOriginCreditChip"
        />
      </Tooltip>
    );
  }

  if (credit.filterId != null) {
    return (
      <Tooltip
        title={
          credit.filter
            ? `Passed "${credit.filter}" on ${credit.provider} — open filter`
            : `Passed filter on ${credit.provider} — open filter`
        }
      >
        <Chip
          size="small"
          variant="outlined"
          color={credit.kind === "broker" ? "primary" : "default"}
          icon={icon}
          label={label}
          component={Link}
          to={`/filter/${credit.filterId}`}
          clickable
          data-testid="sourceOriginCreditChip"
        />
      </Tooltip>
    );
  }

  return (
    <Tooltip
      title={
        credit.filter
          ? `Passed "${credit.filter}" on ${credit.provider}`
          : `Found by ${credit.provider}`
      }
    >
      <Chip
        size="small"
        variant="outlined"
        color={credit.kind === "broker" ? "primary" : "default"}
        icon={icon}
        label={label}
        data-testid="sourceOriginCreditChip"
      />
    </Tooltip>
  );
};

const SourceOrigin = ({ source, readOnly = false }: SourceOriginProps) => {
  const dispatch = useAppDispatch();
  const [updateSource] = useUpdateSourceMutation();
  const { data: streams = [] } = useGetStreamsQuery();

  const [open, setOpen] = useState(false);
  const [originInput, setOriginInput] = useState("");
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showAllCredits, setShowAllCredits] = useState(false);

  const originValue = (source.origin ?? "").trim();
  const hasOrigin = originValue.length > 0;

  const credits = useMemo(
    () => deriveOriginCredits(source.found_by, source.candidates, streams),
    [source.found_by, source.candidates, streams],
  );

  const visibleCredits = showAllCredits
    ? credits
    : credits.slice(0, MAX_VISIBLE_CREDITS);
  const hiddenCount = credits.length - visibleCredits.length;

  const { category, categoryLabel } = hasOrigin
    ? classifyOrigin(originValue)
    : { category: "custom" as OriginCategory, categoryLabel: "Origin" };
  const categoryIcon = CATEGORY_ICON[category];

  const openEditor = () => {
    setOriginInput(originValue);
    setOpen(true);
  };

  const submit = async (value: string | null) => {
    const trimmed = value !== null ? value.trim() : null;
    setIsSubmitting(true);
    const result = await updateSource({
      id: source.id,
      payload: { origin: trimmed || null },
    });
    setIsSubmitting(false);
    if ("error" in result) return;
    dispatch(showNotification("Source origin successfully updated."));
    setOpen(false);
  };

  const trimmedInput = originInput.trim();
  const unchanged = trimmedInput === originValue;

  return (
    <>
      <Box
        sx={{
          flexBasis: "100%",
          display: "flex",
          alignItems: "center",
          minHeight: 32,
          py: 0.25,
        }}
        data-testid="sourceOriginRow"
      >
        <Tooltip title="Where this object originated — broker filter, external marshal/TOM (e.g. Astro-COLIBRI, YSE-PZ, TOM Toolkit), alert stream, or survey">
          <FieldLabel>Origin</FieldLabel>
        </Tooltip>
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            gap: 0.5,
          }}
        >
          {hasOrigin ? (
            <Tooltip
              title={
                readOnly
                  ? `${categoryLabel}: ${originValue}`
                  : `${categoryLabel}: ${originValue} — click to edit`
              }
            >
              <Chip
                size="small"
                data-testid="originChip"
                variant="filled"
                {...(categoryIcon ? { icon: categoryIcon } : {})}
                label={originValue}
                {...(readOnly ? {} : { onClick: openEditor })}
              />
            </Tooltip>
          ) : credits.length === 0 ? (
            <Tooltip
              title={
                readOnly
                  ? "No origin recorded"
                  : "Record where this object came from (e.g. Astro-COLIBRI, YSE-PZ, TOM Toolkit, TNS)"
              }
            >
              <Chip
                size="small"
                data-testid="originChip"
                variant="outlined"
                sx={emptyChipSx}
                label="None"
                {...(readOnly ? {} : { onClick: openEditor })}
              />
            </Tooltip>
          ) : (
            !readOnly && (
              <Tooltip title="Add an explicit origin (e.g. Astro-COLIBRI, YSE-PZ, TOM Toolkit, survey)">
                <Chip
                  size="small"
                  data-testid="originChip"
                  variant="outlined"
                  sx={emptyChipSx}
                  label="+ Origin"
                  onClick={openEditor}
                />
              </Tooltip>
            )
          )}

          {visibleCredits.map((credit) => (
            <CreditChip key={credit.key} credit={credit} />
          ))}

          {hiddenCount > 0 && (
            <Chip
              size="small"
              variant="outlined"
              label={`+${hiddenCount} more`}
              onClick={() => setShowAllCredits(true)}
              data-testid="sourceOriginMoreCredits"
            />
          )}
          {showAllCredits && credits.length > MAX_VISIBLE_CREDITS && (
            <Chip
              size="small"
              variant="outlined"
              label="Show less"
              onClick={() => setShowAllCredits(false)}
            />
          )}
        </Box>
      </Box>

      <EditDialog
        open={open}
        onClose={() => setOpen(false)}
        title="Origin"
        description="Where this object came from — e.g. another marshal (Astro-COLIBRI, YSE-PZ, TOM Toolkit), alert broker, circular, or survey"
        leftAction={
          hasOrigin && (
            <Button
              secondary
              onClick={() => submit(null)}
              disabled={isSubmitting}
              data-testid="clearOriginButton"
            >
              Clear
            </Button>
          )
        }
        actions={
          <Button
            primary
            onClick={() => submit(originInput)}
            disabled={isSubmitting || !trimmedInput || unchanged}
            data-testid="updateOriginSubmitButton"
          >
            Save
          </Button>
        }
      >
        <Autocomplete
          freeSolo
          size="small"
          options={KNOWN_ORIGIN_SUGGESTIONS}
          groupBy={(option) =>
            typeof option === "string" ? "Custom" : option.group
          }
          getOptionLabel={(option) =>
            typeof option === "string" ? option : option.label
          }
          inputValue={originInput}
          onInputChange={(_event, newValue) => setOriginInput(newValue)}
          onChange={(_event, newValue) => {
            if (typeof newValue === "string") {
              setOriginInput(newValue);
            } else if (newValue) {
              setOriginInput(newValue.label);
            }
          }}
          renderInput={(params) => (
            <TextField
              {...params}
              data-testid="updateOriginTextfield"
              label="Origin"
              placeholder="e.g. Astro-COLIBRI, YSE-PZ, TOM Toolkit, TNS"
              autoFocus
              fullWidth
              onKeyDown={(e) => {
                if (e.key === "Enter" && trimmedInput && !unchanged) {
                  e.preventDefault();
                  submit(originInput);
                }
              }}
            />
          )}
        />
      </EditDialog>
    </>
  );
};

export default SourceOrigin;
