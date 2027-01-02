import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import Box from "@mui/material/Box";
import Collapse from "@mui/material/Collapse";
import Grid from "@mui/material/Grid";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import MuiButton from "@mui/material/Button";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import TuneIcon from "@mui/icons-material/Tune";

import { showNotification } from "baselayer/components/Notifications";
import { useAppDispatch } from "../../types/hooks";
import { useSubmitDefaultSurveyEfficiencyMutation } from "../../ducks/default_survey_efficiencies";
import { useGetDefaultObservationPlansQuery } from "../../ducks/default_observation_plans";
import Button from "../Button";
import {
  getAvailableModels,
  MAX_INJECTIONS,
  OptionalInjectionParams,
  SKYMAP_NSIDE_OPTIONS,
  useSurveySimService,
} from "./surveyEfficiencyConfig";

interface DefaultFormErrors {
  numberInjections?: string;
  numberDetections?: string;
  detectionThreshold?: string;
  minimumPhase?: string;
  maximumPhase?: string;
  localizationCumprob?: string;
  minBands?: string;
  mej?: string;
  vej?: string;
  kappa?: string;
  mag?: string;
  dmag?: string;
  log10E0?: string;
}

interface NewDefaultSurveyEfficiencyProps {
  onClose?: ((...args: any[]) => void) | null;
}

const NewDefaultSurveyEfficiency = ({
  onClose = null,
}: NewDefaultSurveyEfficiencyProps) => {
  const dispatch = useAppDispatch();
  const [submitDefaultSurveyEfficiency] =
    useSubmitDefaultSurveyEfficiencyMutation();

  const { hasSurveySim, isLoading: loadingServices } = useSurveySimService();
  const { data: defaultObservationPlanList = [] } =
    useGetDefaultObservationPlansQuery();

  const availableModels = useMemo(
    () => getAvailableModels(hasSurveySim),
    [hasSurveySim],
  );

  const [selectedObservationPlanId, setSelectedObservationPlanId] = useState<
    number | ""
  >("");
  const [modelName, setModelName] = useState<string>("kilonova");
  const [numberInjections, setNumberInjections] = useState<string>(
    hasSurveySim ? "10000" : "1000",
  );
  const [numberDetections, setNumberDetections] = useState<string>(
    hasSurveySim ? "2" : "1",
  );
  const [detectionThreshold, setDetectionThreshold] = useState<string>("5.0");
  const [maximumPhase, setMaximumPhase] = useState<string>("3.0");
  const [minimumPhase, setMinimumPhase] = useState<string>("0.0");
  const [localizationCumprob, setLocalizationCumprob] =
    useState<string>("0.95");

  // Model physics params
  const [mej, setMej] = useState<string>("0.05");
  const [vej, setVej] = useState<string>("0.2");
  const [kappa, setKappa] = useState<string>("1.0");
  const [mag, setMag] = useState<string>("-16.0");
  const [dmag, setDmag] = useState<string>("1.0");
  const [log10E0, setLog10E0] = useState<string>("53.0");

  // Advanced options
  const [advancedOpen, setAdvancedOpen] = useState<boolean>(false);
  const [minBands, setMinBands] = useState<string>("1");
  const [skymapNside, setSkymapNside] = useState<number>(64);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  const userEditedDefaultsRef = useRef(false);

  useEffect(() => {
    if (!loadingServices && !userEditedDefaultsRef.current) {
      setNumberInjections(hasSurveySim ? "10000" : "1000");
      setNumberDetections(hasSurveySim ? "2" : "1");
    }
  }, [hasSurveySim, loadingServices]);

  useEffect(() => {
    if (!availableModels.some((m) => m.value === modelName)) {
      setModelName("kilonova");
    }
  }, [availableModels, modelName]);

  const validationErrors = useMemo(() => {
    const errs: DefaultFormErrors = {};
    const nInj = Number(numberInjections);
    if (!Number.isInteger(nInj) || nInj < 1 || nInj > MAX_INJECTIONS) {
      errs.numberInjections = `Integer 1–${MAX_INJECTIONS.toLocaleString()}`;
    }
    const nDet = Number(numberDetections);
    if (!Number.isInteger(nDet) || nDet < 1) {
      errs.numberDetections = "Integer ≥ 1";
    }
    const snr = Number(detectionThreshold);
    if (!Number.isFinite(snr) || snr <= 0) {
      errs.detectionThreshold = "Must be > 0";
    }
    const minP = Number(minimumPhase);
    const maxP = Number(maximumPhase);
    if (minimumPhase === "" || !Number.isFinite(minP) || minP < 0) {
      errs.minimumPhase = "Must be ≥ 0";
    }
    if (!Number.isFinite(maxP) || maxP <= 0) {
      errs.maximumPhase = "Must be > 0";
    } else if (Number.isFinite(minP) && maxP < minP) {
      errs.maximumPhase = "Must be ≥ min phase";
    }
    const cumprob = Number(localizationCumprob);
    if (!Number.isFinite(cumprob) || cumprob <= 0 || cumprob > 1) {
      errs.localizationCumprob = "Must be in (0, 1]";
    }
    if (hasSurveySim) {
      const bands = Number(minBands);
      if (!Number.isInteger(bands) || bands < 1) {
        errs.minBands = "Integer ≥ 1";
      }
    }
    if (modelName === "fixed_metzger_kn") {
      if (!Number.isFinite(Number(mej)) || Number(mej) <= 0) {
        errs.mej = "Must be > 0";
      }
      if (
        !Number.isFinite(Number(vej)) ||
        Number(vej) <= 0 ||
        Number(vej) >= 1
      ) {
        errs.vej = "Must be in (0, 1)";
      }
      if (!Number.isFinite(Number(kappa)) || Number(kappa) <= 0) {
        errs.kappa = "Must be > 0";
      }
    } else if (modelName === "linear") {
      if (mag === "" || !Number.isFinite(Number(mag)))
        errs.mag = "Invalid number";
      if (dmag === "" || !Number.isFinite(Number(dmag)))
        errs.dmag = "Invalid number";
    } else if (modelName === "afterglow") {
      if (log10E0 === "" || !Number.isFinite(Number(log10E0)))
        errs.log10E0 = "Invalid number";
    }
    return errs;
  }, [
    detectionThreshold,
    dmag,
    hasSurveySim,
    kappa,
    localizationCumprob,
    log10E0,
    mag,
    maximumPhase,
    mej,
    minBands,
    minimumPhase,
    modelName,
    numberDetections,
    numberInjections,
    vej,
  ]);

  const hasErrors = Object.keys(validationErrors).length > 0;
  const selectedModelMeta = availableModels.find((m) => m.value === modelName);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (hasErrors || selectedObservationPlanId === "") return;

    setIsSubmitting(true);
    const optionalInjectionParameters: OptionalInjectionParams = {};
    if (modelName === "fixed_metzger_kn") {
      optionalInjectionParameters.mej = Number(mej);
      optionalInjectionParameters.vej = Number(vej);
      optionalInjectionParameters.kappa = Number(kappa);
    } else if (modelName === "linear") {
      optionalInjectionParameters.mag = Number(mag);
      optionalInjectionParameters.dmag = Number(dmag);
    } else if (modelName === "afterglow") {
      optionalInjectionParameters.log10_E0 = Number(log10E0);
    }
    if (hasSurveySim) {
      const bands = Number(minBands);
      if (Number.isInteger(bands) && bands > 1) {
        optionalInjectionParameters.min_bands = bands;
      }
      if (skymapNside !== 64) {
        optionalInjectionParameters.skymap_nside = skymapNside;
      }
    }

    const payload = {
      localizationCumprob: Number(localizationCumprob),
      numberInjections: Number(numberInjections),
      numberDetections: Number(numberDetections),
      detectionThreshold: Number(detectionThreshold),
      minimumPhase: Number(minimumPhase),
      maximumPhase: Number(maximumPhase),
      modelName,
      optionalInjectionParameters: JSON.stringify(optionalInjectionParameters),
    };

    try {
      await submitDefaultSurveyEfficiency({
        default_observationplan_request_id: selectedObservationPlanId,
        payload,
      }).unwrap();
      dispatch(showNotification("New Default Survey Efficiency saved"));
      if (typeof onClose === "function") {
        onClose();
      }
    } catch {
      // error notification handled by the base query
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <Box
      component="form"
      onSubmit={handleSubmit}
      data-testid="observationplan-request-form"
      noValidate
      sx={{ pt: 0.5 }}
    >
      <Stack spacing={2}>
        <TextField
          select
          fullWidth
          size="small"
          label="Default Observation Plan"
          name="observationPlanSelect"
          value={selectedObservationPlanId}
          onChange={(e) => setSelectedObservationPlanId(Number(e.target.value))}
          required
        >
          {(defaultObservationPlanList ?? []).map((plan: any) => (
            <MenuItem value={plan.id} key={plan.id}>
              {plan.default_plan_name}
            </MenuItem>
          ))}
        </TextField>

        <Grid container spacing={1.5}>
          <Grid size={{ xs: 12 }}>
            <TextField
              select
              fullWidth
              size="small"
              label="Transient Model"
              value={modelName}
              onChange={(e) => setModelName(e.target.value)}
              helperText={selectedModelMeta?.description}
            >
              {availableModels.map((model) => (
                <MenuItem key={model.value} value={model.value}>
                  {model.label}
                </MenuItem>
              ))}
            </TextField>
          </Grid>

          {modelName === "fixed_metzger_kn" && (
            <>
              <Grid size={{ xs: 4 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="M_ej [M☉]"
                  value={mej}
                  onChange={(e) => setMej(e.target.value)}
                  error={Boolean(validationErrors.mej)}
                  helperText={validationErrors.mej}
                  slotProps={{ htmlInput: { step: 0.01, min: 0.001 } }}
                />
              </Grid>
              <Grid size={{ xs: 4 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="v_ej [c]"
                  value={vej}
                  onChange={(e) => setVej(e.target.value)}
                  error={Boolean(validationErrors.vej)}
                  helperText={validationErrors.vej}
                  slotProps={{
                    htmlInput: { step: 0.05, min: 0.01, max: 0.99 },
                  }}
                />
              </Grid>
              <Grid size={{ xs: 4 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="κ [cm²/g]"
                  value={kappa}
                  onChange={(e) => setKappa(e.target.value)}
                  error={Boolean(validationErrors.kappa)}
                  helperText={validationErrors.kappa}
                  slotProps={{ htmlInput: { step: 0.5, min: 0.1 } }}
                />
              </Grid>
            </>
          )}

          {modelName === "linear" && (
            <>
              <Grid size={{ xs: 6 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Peak Abs. Mag"
                  value={mag}
                  onChange={(e) => setMag(e.target.value)}
                  error={Boolean(validationErrors.mag)}
                  helperText={validationErrors.mag}
                  slotProps={{ htmlInput: { step: 0.5 } }}
                />
              </Grid>
              <Grid size={{ xs: 6 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Fade [mag/day]"
                  value={dmag}
                  onChange={(e) => setDmag(e.target.value)}
                  error={Boolean(validationErrors.dmag)}
                  helperText={validationErrors.dmag}
                  slotProps={{ htmlInput: { step: 0.1 } }}
                />
              </Grid>
            </>
          )}

          {modelName === "afterglow" && (
            <Grid size={{ xs: 12 }}>
              <TextField
                fullWidth
                size="small"
                type="number"
                label="log₁₀(E₀ [erg/s])"
                value={log10E0}
                onChange={(e) => setLog10E0(e.target.value)}
                error={Boolean(validationErrors.log10E0)}
                helperText={validationErrors.log10E0}
                slotProps={{ htmlInput: { step: 0.5 } }}
              />
            </Grid>
          )}
        </Grid>

        <Grid container spacing={1.5}>
          <Grid size={{ xs: 6, sm: 3 }}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="Injections"
              value={numberInjections}
              onChange={(e) => {
                userEditedDefaultsRef.current = true;
                setNumberInjections(e.target.value);
              }}
              error={Boolean(validationErrors.numberInjections)}
              helperText={validationErrors.numberInjections}
              slotProps={{
                htmlInput: { min: 1, max: MAX_INJECTIONS, step: 1000 },
              }}
            />
          </Grid>
          <Grid size={{ xs: 6, sm: 3 }}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="Min Detections"
              value={numberDetections}
              onChange={(e) => {
                userEditedDefaultsRef.current = true;
                setNumberDetections(e.target.value);
              }}
              error={Boolean(validationErrors.numberDetections)}
              helperText={validationErrors.numberDetections}
              slotProps={{ htmlInput: { min: 1, step: 1 } }}
            />
          </Grid>
          <Grid size={{ xs: 6, sm: 3 }}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="SNR [σ]"
              value={detectionThreshold}
              onChange={(e) => setDetectionThreshold(e.target.value)}
              error={Boolean(validationErrors.detectionThreshold)}
              helperText={validationErrors.detectionThreshold}
              slotProps={{ htmlInput: { min: 0.5, step: 0.5 } }}
            />
          </Grid>
          <Grid size={{ xs: 6, sm: 3 }}>
            <TextField
              fullWidth
              size="small"
              type="number"
              label="Max Phase [d]"
              value={maximumPhase}
              onChange={(e) => setMaximumPhase(e.target.value)}
              error={Boolean(validationErrors.maximumPhase)}
              helperText={validationErrors.maximumPhase}
              slotProps={{ htmlInput: { min: 0.1, step: 0.5 } }}
            />
          </Grid>
        </Grid>

        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1.5,
          }}
        >
          <MuiButton
            size="small"
            color="inherit"
            onClick={() => setAdvancedOpen((prev) => !prev)}
            startIcon={<TuneIcon fontSize="small" />}
            endIcon={
              <ExpandMoreIcon
                fontSize="small"
                sx={{
                  transform: advancedOpen ? "rotate(180deg)" : "none",
                  transition: "transform 0.2s",
                }}
              />
            }
            sx={{ textTransform: "none", color: "text.secondary", px: 1 }}
          >
            Advanced options
          </MuiButton>

          <Button
            async
            loading={isSubmitting}
            type="submit"
            size="small"
            disabled={
              isSubmitting || hasErrors || selectedObservationPlanId === ""
            }
          >
            Save Default
          </Button>
        </Box>

        <Collapse in={advancedOpen}>
          <Box sx={{ pt: 1.5, borderTop: 1, borderColor: "divider" }}>
            <Grid container spacing={1.5}>
              <Grid size={{ xs: 6, sm: 3 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Cum. Prob."
                  value={localizationCumprob}
                  onChange={(e) => setLocalizationCumprob(e.target.value)}
                  error={Boolean(validationErrors.localizationCumprob)}
                  helperText={validationErrors.localizationCumprob}
                  slotProps={{ htmlInput: { min: 0.01, max: 1, step: 0.05 } }}
                />
              </Grid>
              <Grid size={{ xs: 6, sm: 3 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Min Phase [d]"
                  value={minimumPhase}
                  onChange={(e) => setMinimumPhase(e.target.value)}
                  error={Boolean(validationErrors.minimumPhase)}
                  helperText={validationErrors.minimumPhase}
                  slotProps={{ htmlInput: { min: 0, step: 0.5 } }}
                />
              </Grid>
              {hasSurveySim && (
                <>
                  <Grid size={{ xs: 6, sm: 3 }}>
                    <TextField
                      fullWidth
                      size="small"
                      type="number"
                      label="Min Bands"
                      value={minBands}
                      onChange={(e) => setMinBands(e.target.value)}
                      error={Boolean(validationErrors.minBands)}
                      helperText={validationErrors.minBands}
                      slotProps={{ htmlInput: { min: 1, step: 1 } }}
                    />
                  </Grid>
                  <Grid size={{ xs: 6, sm: 3 }}>
                    <TextField
                      select
                      fullWidth
                      size="small"
                      label="Skymap NSIDE"
                      value={skymapNside}
                      onChange={(e) => setSkymapNside(Number(e.target.value))}
                    >
                      {SKYMAP_NSIDE_OPTIONS.map((nside) => (
                        <MenuItem key={nside} value={nside}>
                          {nside}
                        </MenuItem>
                      ))}
                    </TextField>
                  </Grid>
                </>
              )}
            </Grid>
          </Box>
        </Collapse>
      </Stack>
    </Box>
  );
};

export default NewDefaultSurveyEfficiency;
