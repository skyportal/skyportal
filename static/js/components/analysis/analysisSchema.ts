const isTrue = (value: any) =>
  value === true || ["True", "true", "t"].includes(value);

export interface AnalysisSourceDefaults {
  redshift?: number | null | undefined;
  t0?: number | null | undefined;
}

export const buildSchema = (
  service: any,
  photometry: any[] | undefined,
  sourceDefaults?: AnalysisSourceDefaults,
) => {
  const properties: Record<string, any> = {};
  const uiSchema: Record<string, any> = {};
  const required = ["show_parameters", "show_plots", "show_corner"];
  const fileKeys: string[] = [];
  let acceptsTriggerTime = false;

  Object.entries(service?.optional_analysis_parameters ?? {}).forEach(
    ([key, params]: [string, any]) => {
      if (key === "trigger_time") {
        acceptsTriggerTime = true;
        return;
      }
      if (Array.isArray(params) || typeof params !== "object") {
        if (
          Array.isArray(params) &&
          ["True", "False"].every((val) => params.includes(val))
        ) {
          properties[key] = { type: "boolean" };
        } else {
          properties[key] = {
            type: "string",
            enum: params,
            default: params?.[0],
          };
          required.push(key);
        }
        return;
      }
      if (Array.isArray(params?.enum)) {
        properties[key] = { type: "string", enum: params.enum };
      } else if (params?.type === "file") {
        // rjsf v6 data-url FileWidget loops under MUI v7, so files bypass rjsf.
        fileKeys.push(key);
        return;
      } else if (["number", "string", "boolean"].includes(params?.type)) {
        properties[key] = { type: params.type };
      } else {
        return;
      }

      const title = params.title || key;
      properties[key].title = params.units
        ? `${title} (${params.units})`
        : title;
      if (params.default !== undefined) {
        properties[key].default = params.default;
      } else if (params.enum) {
        properties[key].default = params.enum[0];
      } else if (
        (key === "redshift" || key === "t0") &&
        (properties[key].type === "number" || properties[key].type === "string")
      ) {
        const prefill =
          key === "redshift" ? sourceDefaults?.redshift : sourceDefaults?.t0;
        if (prefill != null) {
          properties[key].default =
            properties[key].type === "string" ? String(prefill) : prefill;
        }
      }
      if (params.description) properties[key].description = params.description;
      if (isTrue(params.required)) required.push(key);
    },
  );

  if (
    service?.optional_analysis_parameters &&
    service.input_data_types?.includes("photometry") &&
    photometry
  ) {
    const filters = [
      ...new Set(photometry.map((p: any) => p.filter).filter(Boolean)),
    ];
    const instruments: Record<number, string> = {};
    photometry.forEach(({ instrument_id, instrument_name }: any) => {
      if (instrument_id && instrument_name && !instruments[instrument_id]) {
        instruments[instrument_id] = instrument_name;
      }
    });
    const instrumentIds = Object.keys(instruments).map(Number);
    properties["input_filters_photometry_filters"] = {
      type: "array",
      title: "Filters",
      items: { type: "string", enum: filters },
      uniqueItems: true,
    };
    properties["input_filters_photometry_instruments"] = {
      type: "array",
      title: "Instruments",
      items: { type: "integer", enum: instrumentIds },
      uniqueItems: true,
    };
    uiSchema["input_filters_photometry_instruments"] = {
      "ui:enumNames": instrumentIds.map((id) => instruments[id]),
    };
  }

  return {
    schema: {
      type: "object",
      properties: {
        ...properties,
        show_parameters: {
          type: "boolean",
          title: "Show Parameters",
          default: true,
        },
        show_plots: { type: "boolean", title: "Show Plots", default: true },
        show_corner: { type: "boolean", title: "Show Corner", default: true },
      },
      required,
    },
    uiSchema,
    fileKeys,
    acceptsTriggerTime,
  };
};

// Options are strings, so 2 picks "2.0".
const sameOption = (option: any, value: any) =>
  String(option) === String(value) ||
  (typeof value === "number" && Number(option) === value);

// A value for a parameter given as a list of options, in the form's own type.
const formValue = (spec: any, value: any) => {
  if (!Array.isArray(spec)) return value;
  if (["True", "False"].every((option) => spec.includes(option))) {
    return isTrue(String(value));
  }
  return spec.find((option: any) => sameOption(option, value)) ?? value;
};

// The analysis_parameters this form sends for a service when a person changes
// only `chosen`: its defaults, with those values over them.
export const formParameters = (
  service: any,
  chosen: Record<string, any> = {},
) => {
  const { schema } = buildSchema(service, undefined);
  const defaults = Object.entries(schema.properties).flatMap(
    ([key, property]: [string, any]) =>
      key.startsWith("show_") || property.default === undefined
        ? []
        : [[key, property.default]],
  );
  const options = service?.optional_analysis_parameters ?? {};
  return {
    ...Object.fromEntries(defaults),
    ...Object.fromEntries(
      Object.entries(chosen).map(([key, value]) => [
        key,
        formValue(options[key], value),
      ]),
    ),
  };
};
