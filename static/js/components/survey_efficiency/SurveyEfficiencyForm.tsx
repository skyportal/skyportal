import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Collapse from "@mui/material/Collapse";
import Grid from "@mui/material/Grid";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import MuiButton from "@mui/material/Button";
import { alpha } from "@mui/material/styles";
import ExpandMoreIcon from "@mui/icons-material/ExpandMore";
import TuneIcon from "@mui/icons-material/Tune";
import dayjs from "dayjs";
import utc from "dayjs/plugin/utc";

import { showNotification } from "baselayer/components/Notifications";

import { useAppDispatch } from "../../types/hooks";
import { useGetGroupsQuery } from "../../ducks/groups";
import { useGetTelescopesQuery } from "../../ducks/telescopes";
import { useGetInstrumentsQuery } from "../../ducks/instruments";
import { useGetAllocationsQuery } from "../../ducks/allocations";
import { useSubmitSurveyEfficiencyObservationsMutation } from "../../ducks/survey_efficiency_observations";
import { useSubmitSurveyEfficiencyObservationPlanMutation } from "../../ducks/survey_efficiency_observation_plans";
import Button from "../Button";
import GroupShareSelect from "../group/GroupShareSelect";
import SearchableValueSelect from "../SearchableValueSelect";
import {
  getAvailableModels,
  MAX_INJECTIONS,
  OptionalInjectionParams,
  SKYMAP_NSIDE_OPTIONS,
  useSurveySimService,
} from "./surveyEfficiencyConfig";

dayjs.extend(utc);

interface FormErrors {
  numberInjections?: string;
  numberDetections?: string;
  detectionThreshold?: string;
  minimumPhase?: string;
  maximumPhase?: string;
  minBands?: string;
  mej?: string;
  vej?: string;
  kappa?: string;
  mag?: string;
  dmag?: string;
  log10E0?: string;
  localizationCumprob?: string;
  startDate?: string;
  endDate?: string;
}

interface SurveyEfficiencyFormProps {
  gcnevent: {
    dateobs?: string;
    localizations?: any[];
    id?: number;
  };
  observationplanRequest?: {
    id?: number;
    allocation?: any;
    allocation_id?: number;
    localization_id?: number;
    payload?: any;
    observation_plans?: any[];
    [key: string]: any;
  } | null;
  onSubmitted?: (() => void) | undefined;
}

const dateInputSx = (theme: any) => ({
  "& input": { colorScheme: theme.palette.mode },
});

const toUtcInputValue = (iso?: string, addDays = 0): string => {
  const base = iso ? dayjs.utc(iso) : dayjs.utc();
  if (!base.isValid()) {
    return dayjs.utc().add(addDays, "day").format("YYYY-MM-DDTHH:mm");
  }
  return base.add(addDays, "day").format("YYYY-MM-DDTHH:mm");
};

const SurveyEfficiencyForm = ({
  gcnevent,
  observationplanRequest = null,
  onSubmitted,
}: SurveyEfficiencyFormProps) => {
  const dispatch = useAppDispatch();
  const [submitSurveyEfficiencyObservations] =
    useSubmitSurveyEfficiencyObservationsMutation();
  const [submitSurveyEfficiencyObservationPlan] =
    useSubmitSurveyEfficiencyObservationPlanMutation();

  const { hasSurveySim, isLoading: loadingServices } = useSurveySimService();
  const { data: telescopeList = [] } = useGetTelescopesQuery();
  const { data: allocationList = [] } = useGetAllocationsQuery();
  const { data: instrumentList = [], isLoading: loadingInstruments } =
    useGetInstrumentsQuery();
  const groupsData = useGetGroupsQuery().data;
  const shareableGroups = groupsData?.all ?? groupsData?.userAccessible ?? [];

  const isObservationPlanMode = Boolean(observationplanRequest?.id);

  const selectableInstruments = useMemo(() => {
    const list = instrumentList || [];
    if (hasSurveySim) return list;
    return list.filter((i: any) => Boolean(i.sensitivity_data));
  }, [instrumentList, hasSurveySim]);

  const availableModels = useMemo(
    () => getAvailableModels(hasSurveySim),
    [hasSurveySim],
  );

  const telLookUp = useMemo(() => {
    const map: Record<string, any> = {};
    telescopeList?.forEach((tel: any) => {
      map[tel.id] = tel;
    });
    return map;
  }, [telescopeList]);

  const locLookUp = useMemo(() => {
    const map: Record<string, any> = {};
    gcnevent?.localizations?.forEach((loc: any) => {
      map[loc.id] = loc;
    });
    return map;
  }, [gcnevent?.localizations]);

  // Observation-mode scope fields
  const [selectedLocalizationId, setSelectedLocalizationId] = useState<
    number | ""
  >("");
  const [selectedInstrumentId, setSelectedInstrumentId] = useState<
    number | null
  >(null);
  const [startDate, setStartDate] = useState<string>(() =>
    toUtcInputValue(gcnevent?.dateobs, 0),
  );
  const [endDate, setEndDate] = useState<string>(() =>
    toUtcInputValue(gcnevent?.dateobs, 7),
  );
  const [localizationCumprob, setLocalizationCumprob] =
    useState<string>("0.95");

  // Shared model + detection fields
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

  // Model-specific physics parameters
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
  const [selectedGroupIds, setSelectedGroupIds] = useState<number[]>([]);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  const userEditedDefaultsRef = useRef(false);

  // Sync defaults once analysis services finish loading if user hasn't edited yet
  useEffect(() => {
    if (!loadingServices && !userEditedDefaultsRef.current) {
      setNumberInjections(hasSurveySim ? "10000" : "1000");
      setNumberDetections(hasSurveySim ? "2" : "1");
    }
  }, [hasSurveySim, loadingServices]);

  // Keep model valid if backend switches
  useEffect(() => {
    if (!availableModels.some((m) => m.value === modelName)) {
      setModelName("kilonova");
    }
  }, [availableModels, modelName]);

  // Initialize localization and instrument defaults in observation mode
  useEffect(() => {
    if (isObservationPlanMode) return;
    const firstLoc = gcnevent?.localizations?.[0];
    if (selectedLocalizationId === "" && firstLoc?.id != null) {
      setSelectedLocalizationId(firstLoc.id);
    }
  }, [gcnevent?.localizations, isObservationPlanMode, selectedLocalizationId]);

  useEffect(() => {
    if (isObservationPlanMode) return;
    if (selectableInstruments.length === 0) {
      setSelectedInstrumentId(null);
      return;
    }
    const stillValid = selectableInstruments.some(
      (i: any) => i.id === selectedInstrumentId,
    );
    if (!stillValid) {
      setSelectedInstrumentId(selectableInstruments[0]?.id ?? null);
    }
  }, [isObservationPlanMode, selectableInstruments, selectedInstrumentId]);

  // Plan summary metadata (observation plan mode)
  const planSummary = useMemo(() => {
    if (!observationplanRequest) return null;
    const alloc =
      observationplanRequest.allocation ??
      allocationList.find(
        (a: any) => a.id === observationplanRequest.allocation_id,
      );
    const inst =
      alloc?.instrument ??
      instrumentList.find((i: any) => i.id === alloc?.instrument_id);
    const tel = inst ? telLookUp[inst.telescope_id] : null;
    const instrumentLabel = inst
      ? tel?.name
        ? `${tel.name} / ${inst.name}`
        : inst.name
      : null;

    const loc = observationplanRequest.localization_id
      ? locLookUp[observationplanRequest.localization_id]
      : gcnevent?.localizations?.[0];
    const localizationLabel = loc?.localization_name ?? loc?.name ?? null;

    const planStart = observationplanRequest.payload?.start_date;
    const planEnd = observationplanRequest.payload?.end_date;
    const windowLabel =
      planStart && planEnd
        ? `${dayjs.utc(planStart).format("MMM D HH:mm")} – ${dayjs.utc(planEnd).format("MMM D HH:mm")} UTC`
        : null;

    const plan = observationplanRequest.observation_plans?.[0];
    const nObs =
      plan?.statistics?.[0]?.statistics?.num_observations ??
      plan?.planned_observations?.length ??
      null;

    return {
      planId: observationplanRequest.id,
      instrumentLabel,
      localizationLabel,
      windowLabel,
      nObs,
    };
  }, [
    allocationList,
    gcnevent?.localizations,
    instrumentList,
    locLookUp,
    observationplanRequest,
    telLookUp,
  ]);

  // Validation
  const validationErrors = useMemo(() => {
    const errs: FormErrors = {};

    const nInj = Number(numberInjections);
    if (!Number.isInteger(nInj) || nInj < 1 || nInj > MAX_INJECTIONS) {
      errs.numberInjections = `Enter an integer between 1 and ${MAX_INJECTIONS.toLocaleString()}`;
    }

    const nDet = Number(numberDetections);
    if (!Number.isInteger(nDet) || nDet < 1) {
      errs.numberDetections = "Must be an integer ≥ 1";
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
      errs.maximumPhase = "Must be ≥ minimum phase";
    }

    if (hasSurveySim) {
      const bands = Number(minBands);
      if (!Number.isInteger(bands) || bands < 1) {
        errs.minBands = "Must be an integer ≥ 1";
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
      if (mag === "" || !Number.isFinite(Number(mag))) {
        errs.mag = "Enter a valid magnitude";
      }
      if (dmag === "" || !Number.isFinite(Number(dmag))) {
        errs.dmag = "Enter a valid fade rate";
      }
    } else if (modelName === "afterglow") {
      if (log10E0 === "" || !Number.isFinite(Number(log10E0))) {
        errs.log10E0 = "Enter a valid number";
      }
    }

    if (!isObservationPlanMode) {
      const cumprob = Number(localizationCumprob);
      if (!Number.isFinite(cumprob) || cumprob <= 0 || cumprob > 1) {
        errs.localizationCumprob = "Must be in (0, 1]";
      }
      const startParsed = dayjs.utc(startDate);
      const endParsed = dayjs.utc(endDate);
      if (!startDate || !startParsed.isValid()) {
        errs.startDate = "Enter a valid start date";
      }
      if (!endDate || !endParsed.isValid()) {
        errs.endDate = "Enter a valid end date";
      }
      if (
        startParsed.isValid() &&
        endParsed.isValid() &&
        !endParsed.isAfter(startParsed)
      ) {
        errs.endDate = "End date must be after start date";
      }
    }

    return errs;
  }, [
    detectionThreshold,
    dmag,
    endDate,
    hasSurveySim,
    isObservationPlanMode,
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
    startDate,
    vej,
  ]);

  const hasErrors = Object.keys(validationErrors).length > 0;

  if (
    !isObservationPlanMode &&
    loadingInstruments &&
    instrumentList.length === 0
  ) {
    return (
      <Box sx={{ display: "flex", justifyContent: "center", py: 3 }}>
        <CircularProgress size={28} />
      </Box>
    );
  }

  const selectedModelMeta = availableModels.find((m) => m.value === modelName);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (hasErrors) return;

    if (!isObservationPlanMode) {
      if (!selectedLocalizationId || !locLookUp[selectedLocalizationId]) {
        dispatch(showNotification("No localization selected", "error"));
        return;
      }
      if (!selectedInstrumentId) {
        dispatch(showNotification("No instrument selected", "error"));
        return;
      }
    }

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

    const basePayload: Record<string, any> = {
      modelName,
      numberInjections: Number(numberInjections),
      numberDetections: Number(numberDetections),
      detectionThreshold: Number(detectionThreshold),
      minimumPhase: Number(minimumPhase),
      maximumPhase: Number(maximumPhase),
      optionalInjectionParameters: JSON.stringify(optionalInjectionParameters),
      group_ids: selectedGroupIds,
    };

    try {
      if (isObservationPlanMode && observationplanRequest?.id != null) {
        await submitSurveyEfficiencyObservationPlan({
          id: observationplanRequest.id,
          data: basePayload,
        }).unwrap();
      } else {
        const loc = locLookUp[selectedLocalizationId as number];
        const obsPayload = {
          ...basePayload,
          startDate: dayjs.utc(startDate).format("YYYY-MM-DDTHH:mm:ss"),
          endDate: dayjs.utc(endDate).format("YYYY-MM-DDTHH:mm:ss"),
          localizationDateobs: loc.dateobs ?? gcnevent.dateobs,
          localizationName: loc.localization_name ?? loc.name,
          localizationCumprob: Number(localizationCumprob),
        };
        await submitSurveyEfficiencyObservations({
          id: selectedInstrumentId as number,
          data: obsPayload,
        }).unwrap();
      }
      onSubmitted?.();
    } catch {
      // Error notification is handled by the base query.
    } finally {
      setIsSubmitting(false);
    }
  };

  const advancedActiveCount =
    (hasSurveySim && Number(minBands) > 1 ? 1 : 0) +
    (hasSurveySim && skymapNside !== 64 ? 1 : 0) +
    (Number(minimumPhase) > 0 ? 1 : 0) +
    (selectedGroupIds.length > 0 ? 1 : 0);

  return (
    <Box
      component="form"
      onSubmit={handleSubmit}
      data-testid="observationplan-request-form"
      noValidate
    >
      <Stack spacing={2}>
        {isObservationPlanMode && planSummary && (
          <Box
            sx={{
              px: 1.5,
              py: 1,
              borderRadius: 2,
              border: 1,
              borderColor: "divider",
              bgcolor: (theme) => alpha(theme.palette.text.primary, 0.03),
              display: "flex",
              flexWrap: "wrap",
              alignItems: "center",
              gap: 1.5,
            }}
          >
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ fontVariantNumeric: "tabular-nums" }}
            >
              <Box
                component="span"
                sx={{ fontWeight: 600, color: "text.primary" }}
              >
                Plan #{planSummary.planId}
              </Box>
              {planSummary.instrumentLabel &&
                ` · ${planSummary.instrumentLabel}`}
              {planSummary.localizationLabel &&
                ` · ${planSummary.localizationLabel}`}
              {planSummary.windowLabel && ` · ${planSummary.windowLabel}`}
              {planSummary.nObs != null &&
                ` · ${Number(planSummary.nObs).toLocaleString()} planned obs`}
            </Typography>
          </Box>
        )}

        {!isObservationPlanMode && (
          <>
            {!hasSurveySim && selectableInstruments.length === 0 && (
              <Alert severity="warning" variant="outlined">
                Legacy SimSurvey requires an instrument with sensitivity data
                configured. Configure a survey-sim analysis service to evaluate
                any instrument.
              </Alert>
            )}
            <Grid container spacing={1.5}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  select
                  fullWidth
                  size="small"
                  label="Localization"
                  name="observationPlanRequestLocalizationSelect"
                  value={selectedLocalizationId}
                  onChange={(e) =>
                    setSelectedLocalizationId(Number(e.target.value))
                  }
                  disabled={!gcnevent?.localizations?.length}
                >
                  {(gcnevent?.localizations ?? []).map((loc: any) => (
                    <MenuItem key={loc.id} value={loc.id}>
                      {loc.localization_name ?? loc.name}
                    </MenuItem>
                  ))}
                </TextField>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <SearchableValueSelect
                  id="instrumentSelectLabel"
                  label="Instrument"
                  size="small"
                  options={selectableInstruments}
                  getOptionLabel={(instrument) =>
                    `${telLookUp[instrument.telescope_id]?.name ?? ""} / ${instrument.name}`
                  }
                  value={selectedInstrumentId}
                  onChange={(value) => setSelectedInstrumentId(value)}
                  sx={{ width: "100%" }}
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 4.5 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="datetime-local"
                  label="Start Date (UTC)"
                  value={startDate}
                  onChange={(e) => setStartDate(e.target.value)}
                  error={Boolean(validationErrors.startDate)}
                  helperText={validationErrors.startDate}
                  slotProps={{ inputLabel: { shrink: true } }}
                  sx={dateInputSx}
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 4.5 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="datetime-local"
                  label="End Date (UTC)"
                  value={endDate}
                  onChange={(e) => setEndDate(e.target.value)}
                  error={Boolean(validationErrors.endDate)}
                  helperText={validationErrors.endDate}
                  slotProps={{ inputLabel: { shrink: true } }}
                  sx={dateInputSx}
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 3 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Cum. Probability"
                  value={localizationCumprob}
                  onChange={(e) => setLocalizationCumprob(e.target.value)}
                  error={Boolean(validationErrors.localizationCumprob)}
                  helperText={validationErrors.localizationCumprob}
                  slotProps={{
                    htmlInput: { min: 0.01, max: 1, step: 0.05 },
                  }}
                />
              </Grid>
            </Grid>
          </>
        )}

        {/* Transient Model + Model-specific physics parameters */}
        <Grid container spacing={1.5} sx={{ alignItems: "flex-start" }}>
          <Grid
            size={{
              xs: 12,
              sm:
                modelName === "fixed_metzger_kn"
                  ? 12
                  : modelName === "linear" || modelName === "afterglow"
                    ? 6
                    : 12,
              md:
                modelName === "fixed_metzger_kn"
                  ? 5
                  : modelName === "linear"
                    ? 6
                    : modelName === "afterglow"
                      ? 8
                      : 12,
            }}
          >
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
              <Grid size={{ xs: 4, md: 2.33 }}>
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
              <Grid size={{ xs: 4, md: 2.33 }}>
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
              <Grid size={{ xs: 4, md: 2.34 }}>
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
              <Grid size={{ xs: 6, sm: 3 }}>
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
              <Grid size={{ xs: 6, sm: 3 }}>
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
            <Grid size={{ xs: 12, sm: 6, md: 4 }}>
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

        {/* Detection Criteria */}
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
              label="SNR Threshold [σ]"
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
              label="Max Phase [days]"
              value={maximumPhase}
              onChange={(e) => setMaximumPhase(e.target.value)}
              error={Boolean(validationErrors.maximumPhase)}
              helperText={validationErrors.maximumPhase}
              slotProps={{ htmlInput: { min: 0.1, step: 0.5 } }}
            />
          </Grid>
        </Grid>

        {/* Advanced Options & Submit Bar */}
        <Box
          sx={{
            display: "flex",
            flexWrap: "wrap",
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
            sx={{
              textTransform: "none",
              color: "text.secondary",
              px: 1,
            }}
          >
            Advanced options
            {advancedActiveCount > 0 ? ` (${advancedActiveCount})` : ""}
          </MuiButton>

          <Button
            async
            loading={isSubmitting}
            type="submit"
            size="small"
            disabled={
              isSubmitting ||
              hasErrors ||
              (!isObservationPlanMode &&
                (!selectedInstrumentId || !selectedLocalizationId))
            }
            data-testid="submitSurveyEfficiencyButton"
          >
            Run Survey Efficiency
          </Button>
        </Box>

        <Collapse in={advancedOpen}>
          <Box
            sx={{
              pt: 1.5,
              borderTop: 1,
              borderColor: "divider",
            }}
          >
            <Grid container spacing={1.5} sx={{ alignItems: "center" }}>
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
              <Grid size={{ xs: 6, sm: 3 }}>
                <TextField
                  fullWidth
                  size="small"
                  type="number"
                  label="Min Phase [days]"
                  value={minimumPhase}
                  onChange={(e) => setMinimumPhase(e.target.value)}
                  error={Boolean(validationErrors.minimumPhase)}
                  helperText={validationErrors.minimumPhase}
                  slotProps={{ htmlInput: { min: 0, step: 0.5 } }}
                />
              </Grid>
              <Grid size={{ xs: 12, sm: hasSurveySim ? 12 : 9 }}>
                <GroupShareSelect
                  groupList={shareableGroups as any}
                  setGroupIDs={setSelectedGroupIds}
                  groupIDs={selectedGroupIds}
                />
              </Grid>
            </Grid>
          </Box>
        </Collapse>
      </Stack>
    </Box>
  );
};

export default SurveyEfficiencyForm;
