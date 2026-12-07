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

  // Custom data state
  const [customBlocks, setCustomBlocks] = useState<any[]>([]);
  const [customVariables, setCustomVariables] = useState<any[]>([]);
  const [customListVariables, setCustomListVariables] = useState<any[]>([]);
  const [customSwitchCases, setCustomSwitchCases] = useState<any[]>([]);
  const [catalogLoaded, setCatalogLoaded] = useState(false);
  const [catalogNames, setCatalogNames] = useState<string[]>([]);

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
    setCatalogLoaded(false);
    Promise.all(
      ["blocks", "variables", "listVariables", "switchCases"].map((elements) =>
        fetchAllElements({ elements }),
      ),
    ).then((results: any[]) =>
      setCatalog(Object.assign({}, ...results.map((result) => result.data))),
    );
  }, [fetchAllElements, mode]);

  useEffect(() => {
    if (!catalog) return;
    const streamName = currentStream?.split(" ")[0];
    const filterByStream = (items: any) =>
      (items || []).filter(
        (item: any) =>
          !streamName ||
          !item.streams?.length ||
          item.streams.includes(streamName),
      );
    setCatalogNames(
      [catalog.variables, catalog.listVariables, catalog.switchCases].flatMap(
        (items: any) => (items || []).map((v: any) => v.name),
      ),
    );
    setCustomBlocks(filterByStream(catalog.blocks));
    setCustomVariables(filterByStream(catalog.variables));
    setCustomListVariables(filterByStream(catalog.listVariables));
    setCustomSwitchCases(filterByStream(catalog.switchCases));
    setCatalogLoaded(true);
  }, [catalog, currentStream]);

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
      customBlocks,
      setCustomBlocks,
      customVariables,
      setCustomVariables,
      customListVariables,
      setCustomListVariables,
      customSwitchCases,
      setCustomSwitchCases,
      catalogLoaded,
      catalogNames,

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
      customBlocks,
      customVariables,
      customListVariables,
      customSwitchCases,
      catalogLoaded,
      catalogNames,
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
