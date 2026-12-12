import Box from "@mui/material/Box";
import MenuItem from "@mui/material/MenuItem";
import Select from "@mui/material/Select";
import Slider from "@mui/material/Slider";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { type KeyboardEvent, useId, useState } from "react";

import { formatTimeBin } from "./photometryTimeBins";

const units = {
  min: { minutes: 1, sliderMax: 60, step: 1 },
  hr: { minutes: 60, sliderMax: 48, step: 0.25 },
  day: { minutes: 1440, sliderMax: 30, step: 0.25 },
};

type Unit = keyof typeof units;

const getSliderMax = (value: number, unit: Unit) => {
  const { sliderMax, step } = units[unit];
  return Math.max(sliderMax, Math.ceil(value / step) * step);
};

const PhotometryTimeBinControl = ({
  widthMinutes,
  onWidthChange,
}: {
  widthMinutes: number;
  onWidthChange: (minutes: number) => void;
}) => {
  const labelId = useId();
  const [unit, setUnit] = useState<Unit>("min");
  const [sliderMax, setSliderMax] = useState(units.min.sliderMax);
  const [draft, setDraft] = useState<string | null>(null);
  const { minutes, step } = units[unit];
  const width = Number((widthMinutes / minutes).toPrecision(12));
  const typedMinutes = Number(draft) * minutes;
  const invalid =
    draft !== null &&
    draft !== "" &&
    (!Number.isFinite(typedMinutes) || typedMinutes < 0);

  const commitDraft = () => {
    if (draft === null || invalid) return;
    if (draft !== "") {
      setSliderMax(getSliderMax(Number(draft), unit));
      onWidthChange(typedMinutes);
    }
    setDraft(null);
  };

  return (
    <Box sx={{ minWidth: 0, maxWidth: "23rem", pb: 0.75 }}>
      <Typography id={labelId}>Time bin</Typography>
      <Box
        sx={{
          display: "flex",
          flexWrap: "wrap",
          alignItems: "center",
          gap: 1,
        }}
      >
        <Slider
          aria-labelledby={labelId}
          getAriaValueText={(value) => formatTimeBin(value * minutes)}
          valueLabelFormat={(value) => formatTimeBin(value * minutes)}
          valueLabelDisplay="auto"
          value={width}
          min={0}
          max={sliderMax}
          step={step}
          onChange={(_event, value) => {
            setDraft(null);
            onWidthChange(Number(value) * minutes);
          }}
          size="small"
          sx={{ flex: "1 1 5rem", mx: 0.5 }}
        />
        <TextField
          label="Width"
          type="number"
          size="small"
          value={draft ?? width}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={commitDraft}
          error={invalid}
          sx={{ width: "6rem" }}
          slotProps={{
            htmlInput: {
              min: 0,
              step: "any",
              "aria-label": "Time bin width",
              onKeyDown: (event: KeyboardEvent<HTMLInputElement>) => {
                if (event.key === "Enter") {
                  event.preventDefault();
                  event.currentTarget.blur();
                }
              },
            },
          }}
        />
        <Select
          value={unit}
          onChange={(event) => {
            const nextUnit = event.target.value as Unit;
            setDraft(null);
            setUnit(nextUnit);
            setSliderMax(
              getSliderMax(widthMinutes / units[nextUnit].minutes, nextUnit),
            );
          }}
          size="small"
          inputProps={{ "aria-label": "Time bin unit" }}
        >
          <MenuItem value="min">min</MenuItem>
          <MenuItem value="hr">hr</MenuItem>
          <MenuItem value="day">day</MenuItem>
        </Select>
      </Box>
      <Typography
        variant="caption"
        color={invalid ? "error" : "text.secondary"}
      >
        {invalid ? "Enter a non-negative width." : "0 turns binning off."}
      </Typography>
    </Box>
  );
};

export default PhotometryTimeBinControl;
