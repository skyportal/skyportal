import React, { useState, createContext, useEffect, useMemo } from "react";
import { useFilterManipulation, useFilterFactories } from "../hooks/useFilter";
import { useDialogStates } from "../hooks/useDialog";
import {
  useLazyGetFilterElementsQuery,
  useFilterSchema,
} from "../ducks/boom_filter_modules";
import { useBoomFilterVersion } from "../ducks/boom_filter";
import {
  convertToMongoAggregation,
  formatMongoAggregation,
  isValidPipeline,
} from "../utils/mongoPipelineBuilder";
import { compileFilterPipeline } from "../utils/compileFilterPipeline";
import { flattenFieldOptions } from "../constants/filterConstants";
import { isRawMongoPipeline } from "../components/filter/boom/pipelineFormat";

export const UnifiedBuilderContext = createContext<any>(undefined);

export const VARIABLE_KINDS = ["variables", "listVariables", "switchCases"];

interface UnifiedBuilderProviderProps {
  children: React.ReactNode;
  mode?: string;
}

export const UnifiedBuilderProvider = ({
  children,
  mode = "filter",
}: UnifiedBuilderProviderProps) => {
  const [fetchAllElements] = useLazyGetFilterElementsQuery();

  // Core state
  const [filters, setFilters] = useState<any[]>([]);
  const [collapsedBlocks, setCollapsedBlocks] = useState<any>({});
  const [hasInitialized, setHasInitialized] = useState(false);

  // Local filter state management to persist across view changes
  const [localFilterData, setLocalFilterData] = useState<any>(null);
  const [hasBeenModified, setHasBeenModified] = useState(false);

  // Projection fields state (primarily for annotations)
  const [projectionFields, setProjectionFields] = useState<any[]>([]);

  const [pinnedVariables, setPinnedVariables] = useState<any>(null);

  // Local filters updater function reference (for FilterBuilderContent)
  const [localFiltersUpdater, setLocalFiltersUpdater] = useState<any>(null);

  const { data: store_schema } = useFilterSchema();

  const [schema, setSchema] = useState<any>(null);
  const [fieldOptions, setFieldOptions] = useState<any[]>([]);

  useEffect(() => {
    if (store_schema) {
      setSchema(store_schema);
      setFieldOptions(flattenFieldOptions(store_schema));
    }
  }, [store_schema]);

  const { data: boomFilterVersion } = useBoomFilterVersion();
  const currentStream = boomFilterVersion?.stream?.name;

  const [catalog, setCatalog] = useState<any>(null);

  useEffect(() => {
    setCatalog(null);
    Promise.all(
      ["blocks", ...VARIABLE_KINDS].map((elements) =>
        fetchAllElements({ elements }),
      ),
    ).then((results: any[]) =>
      setCatalog(Object.assign({}, ...results.map((result) => result.data))),
    );
  }, [fetchAllElements, mode]);

  const streamName = currentStream?.split(" ")[0];
  const shared: any = useMemo(() => {
    const filterByStream = (items: any) =>
      (items || []).filter(
        (item: any) =>
          !streamName ||
          !item.streams?.length ||
          item.streams.includes(streamName),
      );
    return Object.fromEntries(
      ["blocks", ...VARIABLE_KINDS].map((kind) => [
        kind,
        filterByStream(catalog?.[kind]),
      ]),
    );
  }, [catalog, streamName]);

  const [customVariables, customListVariables, customSwitchCases] = useMemo(
    () =>
      VARIABLE_KINDS.map((kind) => {
        const pinned = pinnedVariables?.[kind] ?? [];
        return [
          ...shared[kind].map((v: any) => {
            const own = pinned.find((p: any) => p.name === v.name);
            if (
              !own?.listCondition ||
              own.listCondition.field !== v.listCondition?.field
            ) {
              return own ?? v;
            }
            const options = own.listCondition.subFieldOptions ?? [];
            return {
              ...own,
              listCondition: {
                ...own.listCondition,
                subFieldOptions: [
                  ...options,
                  ...(v.listCondition.subFieldOptions ?? []).filter(
                    (o: any) => !options.some((x: any) => x.label === o.label),
                  ),
                ],
              },
            };
          }),
          ...pinned.filter(
            (p: any) => !shared[kind].some((v: any) => v.name === p.name),
          ),
        ];
      }),
    [shared, pinnedVariables],
  );

  const catalogNames = useMemo(
    () =>
      VARIABLE_KINDS.flatMap((kind) =>
        (catalog?.[kind] || []).map((v: any) => v.name),
      ),
    [catalog],
  );

  const [
    setCustomBlocks,
    setCustomVariables,
    setCustomListVariables,
    setCustomSwitchCases,
  ] = useMemo(
    () =>
      ["blocks", ...VARIABLE_KINDS].map(
        (kind) => (update: (items: any[]) => any[]) => {
          setCatalog((prev: any) => ({
            ...prev,
            [kind]: update(prev?.[kind] ?? []),
          }));
          if (kind !== "blocks") {
            setPinnedVariables(
              (prev: any) =>
                prev && { ...prev, [kind]: update(prev[kind] ?? []) },
            );
          }
        },
      ),
    [],
  );

  const currentData = filters;
  const setCurrentData = setFilters;

  // Get hook functionalities
  const dataManipulation = useFilterManipulation(currentData, setCurrentData);
  const factories = useFilterFactories();
  const dialogs = useDialogStates();

  const generateMongoQuery = useMemo(() => {
    let pipeline: any;
    return () =>
      (pipeline ??= compileFilterPipeline({
        filters,
        projectionFields,
        schema,
        fieldOptions,
        customVariables,
        customListVariables,
        customSwitchCases,
      }));
  }, [
    filters,
    projectionFields,
    schema,
    fieldOptions,
    customVariables,
    customListVariables,
    customSwitchCases,
  ]);

  const getFormattedMongoQuery = useMemo(() => {
    let text: string | undefined;
    return () => (text ??= formatMongoAggregation(generateMongoQuery()));
  }, [generateMongoQuery]);

  const hasValidQuery = useMemo(() => {
    let valid: boolean | undefined;
    const check = () => {
      // Use localFilterData if it exists and has been modified, otherwise use filters
      const dataToCheck =
        hasBeenModified && localFilterData ? localFilterData : filters;
      // Already a raw pipeline (active in boom); no need to re-run the
      // block-tree validator over it.
      if (isRawMongoPipeline(dataToCheck)) {
        return true;
      }
      const pipeline = convertToMongoAggregation(
        dataToCheck,
        schema,
        fieldOptions,
        customVariables,
        customListVariables,
        customSwitchCases,
        [], // No annotation fields for validation
        false, // Not in annotation mode for validation
      );
      return isValidPipeline(pipeline);
    };
    return () => (valid ??= check());
  }, [
    hasBeenModified,
    localFilterData,
    filters,
    schema,
    fieldOptions,
    customVariables,
    customListVariables,
    customSwitchCases,
  ]);

  const value = useMemo(
    () => ({
      mode,
      schema,
      fieldOptions,

      filters: currentData,
      setFilters: setCurrentData,
      collapsedBlocks,
      setCollapsedBlocks,
      hasInitialized,
      setHasInitialized,

      // Local filter state management
      localFilterData,
      setLocalFilterData,
      hasBeenModified,
      setHasBeenModified,

      // Projection fields state
      projectionFields,
      setProjectionFields,

      // Custom data
      customBlocks: shared.blocks,
      setCustomBlocks,
      customVariables,
      setCustomVariables,
      customListVariables,
      setCustomListVariables,
      customSwitchCases,
      setCustomSwitchCases,
      catalogLoaded: !!catalog,
      catalogNames,
      sharedVariables: shared,
      pinnedVariables,
      setPinnedVariables,

      // Local filters updater (for filter mode)
      localFiltersUpdater,
      setLocalFiltersUpdater,

      // Spread hook functionalities
      ...dataManipulation,
      ...factories,
      ...dialogs,

      // MongoDB aggregation functions
      generateMongoQuery,
      getFormattedMongoQuery,
      hasValidQuery,
    }),
    [
      mode,
      schema,
      fieldOptions,
      currentData,
      setCurrentData,
      collapsedBlocks,
      hasInitialized,
      localFilterData,
      hasBeenModified,
      projectionFields,
      setCustomBlocks,
      customVariables,
      setCustomVariables,
      customListVariables,
      setCustomListVariables,
      customSwitchCases,
      setCustomSwitchCases,
      catalog,
      catalogNames,
      shared,
      pinnedVariables,
      localFiltersUpdater,
      dataManipulation,
      factories,
      dialogs,
      generateMongoQuery,
      getFormattedMongoQuery,
      hasValidQuery,
    ],
  );

  return (
    <UnifiedBuilderContext.Provider value={value}>
      {children}
    </UnifiedBuilderContext.Provider>
  );
};
