import { useMemo, useState, useEffect, useCallback, useRef } from "react";
import {
  Alert,
  Button,
  Box,
  Chip,
  CircularProgress,
  Link,
  Tooltip,
  Typography,
} from "@mui/material";
import {
  Code as CodeIcon,
  ContentPaste as ContentPasteIcon,
  Note as NoteIcon,
  Save as SaveIcon,
  Update as UpdateIcon,
} from "@mui/icons-material";
import { useNavigate } from "react-router-dom";
import { useAppDispatch } from "../../../types/hooks";
import { useFilterBuilder } from "../../../hooks/useContexts";
import { VARIABLE_KINDS } from "../../../contexts/UnifiedBuilderContext";
import { flattenFieldOptions } from "../../../constants/filterConstants";
import AddVariableDialog from "./dialog/AddVariableDialog";
import BlockComponent from "./block/BlockComponent";
import AddListConditionDialog from "./dialog/AddListConditionDialog";
import AddSwitchDialog from "./dialog/AddSwitchDialog";
import SaveBlockDialogMenu from "./block/SaveBlockDialogMenu";
import ImportPipelineDialog from "./dialog/ImportPipelineDialog";
import SaveVersionDialog from "./dialog/SaveVersionDialog";
import ConfirmDeletionDialog from "../../ConfirmDeletionDialog";
import SegmentedControl from "../../SegmentedControl";
import { VersionSelect } from "./FilterVersionLabel";
import { shortFid } from "./filterVersions";
import PipelineViewer from "./dialog/PipelineViewer";
import MongoPipelineEditor from "./MongoPipelineEditor";
import { isRawMongoPipeline } from "./pipelineFormat";
import usePipelineConversion from "./usePipelineConversion";
import { filterBuilderStyles } from "../../../styles/componentStyles";
import { showNotification } from "baselayer/components/Notifications";

import {
  useBoomFilterVersion,
  useUpdateBoomGroupFilterMutation,
} from "../../../ducks/boom_filter";
import { useFilterSchema } from "../../../ducks/boom_filter_modules";
import { brokerFilterTargetId } from "../../../ducks/brokerFilterTarget";

interface FilterBuilderContentProps {
  onToggleAnnotationBuilder?: (...a: any[]) => void;
  filter?: any;
  setShowAnnotationBuilder?: (...a: any[]) => void;
  // Survey override for callers without a filter version (Lasair query builder).
  survey?: string;
}

const EDITOR_MODES = [
  { value: "blocks", label: "Filter UI" },
  { value: "mongo", label: "MongoDB" },
] as const;

// Helper function to recursively collect all block IDs (excluding root blocks)
const collectAllBlockIds = (blocks: any, isRoot = true): any[] => {
  const blockIds: any[] = [];

  if (!blocks || !Array.isArray(blocks)) return blockIds;

  blocks.forEach((block: any) => {
    if (!block || block.category !== "block") return;

    // Don't collect root block IDs, only nested ones
    if (!isRoot && block.id) {
      blockIds.push(block.id);
    }

    // Recursively collect from children
    if (block.children && block.children.length > 0) {
      const childBlockIds = collectAllBlockIds(block.children, false);
      blockIds.push(...childBlockIds);
    }
  });

  return blockIds;
};

const definitionOf = (value: any): any =>
  Array.isArray(value)
    ? value.map(definitionOf)
    : value && typeof value === "object"
      ? Object.keys(value)
          .filter(
            (key) =>
              ![
                "created_at",
                "updated_at",
                "streams",
                "subFieldOptions",
              ].includes(key),
          )
          .sort()
          .map((key) => [key, definitionOf(value[key])])
      : value;

const FilterBuilderContent = ({
  onToggleAnnotationBuilder,
  filter,
  setShowAnnotationBuilder,
  survey,
}: FilterBuilderContentProps) => {
  const {
    setMongoDialog,
    hasValidQuery,
    collapsedBlocks,
    setCollapsedBlocks,
    generateMongoQuery,
    setFilters,
    setLocalFiltersUpdater,
    // Use context state for local filter management
    localFilterData,
    setLocalFilterData,
    hasBeenModified,
    setHasBeenModified,
    // Get the factory function for creating default conditions
    createDefaultCondition,
    projectionFields,
    setProjectionFields,
    catalogLoaded,
    fieldOptions: builderFieldOptions,
    customVariables,
    customListVariables,
    customSwitchCases,
    sharedVariables,
    pinnedVariables,
    setPinnedVariables,
  } = useFilterBuilder();
  const navigate = useNavigate();
  const dispatch = useAppDispatch();
  const { data: filter_v, refetch: refetchFilterVersion } =
    useBoomFilterVersion();
  const [updateGroupFilter, { isLoading: saving }] =
    useUpdateBoomGroupFilterMutation();
  const {
    data: store_schema,
    isError: schemaError,
    isFetching: schemaFetching,
    survey: resolvedSurvey,
  } = useFilterSchema(survey);
  // The broker has no filter schema for this survey (e.g. WINTER on BOOM): the
  // field/operator vocabularies are empty, so the block builder can't work.
  const schemaUnavailable =
    !!resolvedSurvey && !schemaFetching && (schemaError || !store_schema);

  const [fieldOptions, setFieldOptions] = useState<any[]>([]);

  // Read-only viewer state for raw Mongo pipelines that can't be rendered as blocks.
  const [showPipeline, setShowPipeline] = useState(true);
  const [pipelineView, setPipelineView] = useState("complete");
  // True when the active version carries no block tree, so the builder is
  // showing the broker's pipeline rather than an imported raw filter.
  const [noBlockTree, setNoBlockTree] = useState(false);
  // "mongo" edits the pipeline as raw JSON instead of blocks.
  const [editorMode, setEditorMode] = useState<"blocks" | "mongo">("blocks");
  // Blocks left when switching to MongoDB, restored if the pipeline is unchanged.
  const blocksStash = useRef<any>(null);
  const mongoTextInvalid = useRef(false);
  const [loadedFid, setLoadedFid] = useState<string | null>(null);
  const [expandedStages, setExpandedStages] = useState<Set<any>>(new Set());
  const [importOpen, setImportOpen] = useState(false);
  const [saveOpen, setSaveOpen] = useState(false);
  const [shownFid, setShownFid] = useState<string | null>(null);
  const [pendingShowFid, setPendingShowFid] = useState<string | null>(null);
  const [lastActiveFid, setLastActiveFid] = useState(filter?.active_fid);
  if (filter?.active_fid !== lastActiveFid) {
    setLastActiveFid(filter?.active_fid);
    if (!hasBeenModified) setShownFid(null);
    else if (shownFid === null) setShownFid(lastActiveFid);
  }
  const displayedFid: string | undefined = shownFid ?? filter?.active_fid;
  const failedConversion = useRef<string | null>(null);
  const converted = useRef<any>(null);
  const [conversionError, setConversionError] = useState<string | null>(null);
  const { convert, adopt, saveNewVariables, clearConversion } =
    usePipelineConversion(filter_v?.stream?.name);
  const handleStageToggle = useCallback((index: number) => {
    setExpandedStages((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }, []);

  // Helper function to create an empty filter with a default empty condition
  const createEmptyFilterWithDefaultCondition = useCallback(
    () => [
      {
        id: "root-block",
        category: "block",
        operator: "and",
        children: [createDefaultCondition()],
      },
    ],
    [createDefaultCondition],
  );

  // Initialize local filter data when filter prop changes
  useEffect(() => {
    // Don't override if user has already made modifications
    if (hasBeenModified) {
      return;
    }
    if (
      displayedFid &&
      filter?.fv &&
      !filter.fv.some((version: any) => version.fid === displayedFid)
    ) {
      return;
    }

    // Helper to collapse all blocks after loading filter data
    const collapseAllBlocks = (filterData: any) => {
      if (setCollapsedBlocks && filterData) {
        const allBlockIds = collectAllBlockIds(filterData);
        if (allBlockIds.length > 0) {
          setCollapsedBlocks((prev: any) => {
            const newCollapsed = { ...prev };
            allBlockIds.forEach((id: any) => {
              newCollapsed[id] = true;
            });
            return newCollapsed;
          });
        }
      }
    };

    setPinnedVariables(
      filter?.filters?.find((v: any) => v.fid === displayedFid)?.version
        ?.variables ?? null,
    );

    // First, check if we have filter data in the expected structure
    if (filter && filter.filters && displayedFid) {
      // This seems to be the original working structure
      const activeFilters = filter.filters.filter(
        (version: any) => version.fid === displayedFid,
      );

      if (activeFilters.length > 0 && activeFilters[0].version) {
        const versionData = activeFilters[0].version;

        if (versionData.filters) {
          setNoBlockTree(false);
          setEditorMode(
            isRawMongoPipeline(versionData.filters) ? "mongo" : "blocks",
          );
          setLoadedFid(displayedFid);
          mongoTextInvalid.current = false;
          setLocalFilterData(versionData.filters);
          if (setFilters) {
            setFilters(versionData.filters);
          }
          // Restore projection fields if they exist
          if (versionData.projectionFields && setProjectionFields) {
            setProjectionFields(versionData.projectionFields);
          }
          // Collapse blocks after loading
          collapseAllBlocks(versionData.filters);
          return;
        }

        // Fallback: handle old format where version[0] contains filter data
        if (Array.isArray(versionData) && versionData[0]) {
          // Convert the original structure to editable format
          // Extract the actual filter blocks from version[0]
          const editableData = versionData;

          setNoBlockTree(false);
          setEditorMode("blocks");
          setLocalFilterData(editableData);
          if (setFilters) {
            setFilters(editableData);
          }
          // Collapse blocks after loading
          collapseAllBlocks(editableData);
          return;
        }
      }
    }

    // Fallback: try the pipeline structure
    if (filter && filter.fv && displayedFid) {
      const activeVersion = filter.fv.find(
        (version: any) => version.fid === displayedFid,
      );

      if (activeVersion && activeVersion.pipeline) {
        try {
          const pipelineData = JSON.parse(activeVersion.pipeline);
          // Reached only when no block tree was stored for the active version,
          // which is a different situation from a filter imported as a raw
          // pipeline even though both end up read-only.
          setNoBlockTree(true);
          setEditorMode("blocks");
          setLocalFilterData(pipelineData);
          if (setFilters && pipelineData) {
            setFilters(pipelineData);
          }
          // Collapse blocks after loading
          collapseAllBlocks(pipelineData);
        } catch (error) {
          console.error("Error parsing pipeline data:", error);
          const emptyFilter = createEmptyFilterWithDefaultCondition();
          setLocalFilterData(emptyFilter);
          if (setFilters) {
            setFilters(emptyFilter);
          }
        }
      } else {
        const emptyFilter = createEmptyFilterWithDefaultCondition();
        setLocalFilterData(emptyFilter);
        if (setFilters) {
          setFilters(emptyFilter);
        }
      }
    } else {
      setLocalFilterData(
        (prev: any) => prev ?? createEmptyFilterWithDefaultCondition(),
      );
    }
  }, [
    filter,
    displayedFid,
    setFilters,
    hasBeenModified,
    createEmptyFilterWithDefaultCondition,
    setCollapsedBlocks,
    setLocalFilterData,
    setProjectionFields,
    setPinnedVariables,
  ]);

  // Update context filters when local filter data changes
  useEffect(() => {
    if (localFilterData && setFilters) {
      setFilters(localFilterData);
    }
  }, [localFilterData, setFilters]);

  useEffect(() => {
    if (store_schema) {
      setFieldOptions(flattenFieldOptions(store_schema));
    }
  }, [store_schema]);

  // Callback to handle filter updates from child components
  const handleFilterUpdate = useCallback(
    (updatedFilters: any) => {
      setHasBeenModified(true); // Mark as modified to prevent useEffect override
      setLocalFilterData(updatedFilters);
      // Also update the context immediately for MongoDB generation
      if (setFilters) {
        setFilters(updatedFilters);
      }
    },
    [setHasBeenModified, setLocalFilterData, setFilters],
  );

  // Set the local filters updater in the context so dialogs can access it
  useEffect(() => {
    if (setLocalFiltersUpdater) {
      setLocalFiltersUpdater(() => handleFilterUpdate);
    }
  }, [setLocalFiltersUpdater, handleFilterUpdate]);

  // Use local filter data or fallback to context filters
  const { filters: contextFilters } = useFilterBuilder();
  const filtersToRender = localFilterData || contextFilters;

  // Imported filters arrive as a raw Mongo pipeline the block builder can't render.
  const rawPipeline = isRawMongoPipeline(filtersToRender)
    ? filtersToRender
    : null;
  const mongoMode = editorMode === "mongo";
  const queryReady = mongoMode ? !!rawPipeline : hasValidQuery();

  useEffect(() => {
    if (
      !rawPipeline ||
      mongoMode ||
      hasBeenModified ||
      !catalogLoaded ||
      !builderFieldOptions?.length
    ) {
      return;
    }
    const key = JSON.stringify(rawPipeline);
    if (failedConversion.current === key) return;
    const result = convert(rawPipeline);
    if (!result.filters) {
      failedConversion.current = key;
      setConversionError(result.error);
      return;
    }
    converted.current = result;
    setHasBeenModified(true);
    setLocalFilterData(result.filters);
    setFilters?.(result.filters);
    setProjectionFields?.(result.projectionFields);
    adopt(rawPipeline, result);
  }, [
    rawPipeline,
    mongoMode,
    hasBeenModified,
    catalogLoaded,
    builderFieldOptions,
    convert,
    adopt,
    setHasBeenModified,
    setLocalFilterData,
    setFilters,
    setProjectionFields,
  ]);

  // The newest version that still has a block tree, so a version saved without
  // one does not dead-end the user.
  const lastEditableVersion = useMemo(() => {
    if (!noBlockTree) return null;
    const withTree = new Set(
      ((filter as any)?.filters || [])
        .filter((v: any) => {
          const tree = Array.isArray(v?.version)
            ? v.version
            : v?.version?.filters;
          return tree && !isRawMongoPipeline(tree);
        })
        .map((v: any) => v.fid),
    );
    const candidates = ((filter as any)?.fv || []).filter((v: any) =>
      withTree.has(v.fid),
    );
    candidates.sort(
      (a: any, b: any) => (a.created_at || 0) - (b.created_at || 0),
    );
    return candidates.length ? candidates[candidates.length - 1] : null;
  }, [noBlockTree, filter]);
  const openVersion = (fid: string) => {
    setPendingShowFid(null);
    setHasBeenModified(false);
    converted.current = null;
    clearConversion();
    setConversionError(null);
    setShownFid(fid === filter?.active_fid ? null : fid);
  };

  const requestOpenVersion = (fid: string) => {
    if (fid === displayedFid) return;
    const untouched =
      converted.current?.filters === localFilterData &&
      converted.current?.projectionFields === projectionFields;
    if (hasBeenModified && !untouched) setPendingShowFid(fid);
    else openVersion(fid);
  };

  const handleCopy = useCallback(() => {
    navigator.clipboard?.writeText(JSON.stringify(rawPipeline, null, 2));
  }, [rawPipeline]);
  const handleCopyStage = useCallback(
    (stageName: string, stageContent: any) => {
      navigator.clipboard?.writeText(
        JSON.stringify({ [stageName]: stageContent }, null, 2),
      );
    },
    [],
  );

  const changedVariables = useMemo(
    () =>
      VARIABLE_KINDS.flatMap((kind) =>
        (pinnedVariables?.[kind] ?? [])
          .filter((pinned: any) => {
            const current = sharedVariables[kind].find(
              (v: any) => v.name === pinned.name,
            );
            return (
              current &&
              JSON.stringify(definitionOf(current)) !==
                JSON.stringify(definitionOf(pinned))
            );
          })
          .map((pinned: any) => ({ kind, name: pinned.name })),
      ),
    [pinnedVariables, sharedVariables],
  );

  const takeSharedVariable = ({ kind, name }: any) => {
    setHasBeenModified(true);
    setPinnedVariables((prev: any) => ({
      ...prev,
      [kind]: prev[kind].filter((v: any) => v.name !== name),
    }));
  };

  // Find the most nested non-collapsed block to make its header sticky
  // Use useMemo to ensure this recalculates when filters or collapsedBlocks change
  const getMostNestedNonCollapsedBlock = useMemo(() => {
    if (!filtersToRender || filtersToRender.length === 0)
      return { blockId: null, path: [] };

    // Recursively find the deepest non-collapsed block
    const findDeepest = (blocks: any, path: any[] = [], depth = 0): any => {
      let deepestBlock: any = { blockId: null, path: [], depth: -1 };

      for (let i = 0; i < blocks.length; i++) {
        const block = blocks[i];
        if (!block || !block.id || block.category !== "block") continue;

        const currentPath = [...path, i];
        // Root blocks (depth 0) are never collapsed, only nested blocks can be collapsed
        const isCollapsed = depth > 0 && collapsedBlocks?.[block.id] === true;

        if (!isCollapsed) {
          // This block is not collapsed, it's a candidate for sticky header
          if (depth >= deepestBlock.depth) {
            deepestBlock = { blockId: block.id, path: currentPath, depth };
          }

          // If this block has children blocks, recursively search them
          if (block.children && block.children.length > 0) {
            const childBlocks = block.children.filter(
              (child: any) => child?.category === "block",
            );
            if (childBlocks.length > 0) {
              const deepestChild = findDeepest(
                childBlocks,
                currentPath,
                depth + 1,
              );
              // Only update if we found a deeper block
              if (
                deepestChild.blockId &&
                deepestChild.depth > deepestBlock.depth
              ) {
                deepestBlock = deepestChild;
              }
            }
          }
        }
      }

      return deepestBlock;
    };

    const result = findDeepest(filtersToRender);
    return result;
  }, [filtersToRender, collapsedBlocks]);

  const handleShowMongoQuery = () => {
    setMongoDialog({ open: true });
  };

  const handleEditorModeChange = (mode: "blocks" | "mongo") => {
    if (mode === editorMode) return;
    if (mode === "mongo") {
      setEditorMode(mode);
      mongoTextInvalid.current = false;
      // An untouched builder still compiles to a bare $project; start empty.
      const pipeline =
        (hasBeenModified || displayedFid) && queryReady
          ? generateMongoQuery()
          : [];
      blocksStash.current = {
        filters: filtersToRender,
        projectionFields,
        pipeline: JSON.stringify(pipeline),
        modified: hasBeenModified,
      };
      setProjectionFields?.([]);
      handleFilterUpdate(pipeline);
      return;
    }
    // Leaving would discard the pipeline, so stay until it fits in blocks.
    const stayInMongo = (message: string) =>
      dispatch(showNotification(message, "warning"));
    if (mongoTextInvalid.current) {
      stayInMongo(
        "Fix or clear the MongoDB pipeline before switching to the filter UI.",
      );
      return;
    }
    const stash = blocksStash.current;
    if (stash && stash.pipeline === JSON.stringify(rawPipeline ?? [])) {
      blocksStash.current = null;
      setEditorMode(mode);
      setProjectionFields?.(stash.projectionFields ?? []);
      handleFilterUpdate(stash.filters);
      setHasBeenModified(stash.modified);
      return;
    }
    const result = rawPipeline ? convert(rawPipeline) : null;
    if (result && !result.filters) {
      stayInMongo(
        `Staying in MongoDB: the blocks can't show this pipeline because ${result.error}.`,
      );
      return;
    }
    blocksStash.current = null;
    setEditorMode(mode);
    if (!result) {
      handleFilterUpdate(createEmptyFilterWithDefaultCondition());
      return;
    }
    setProjectionFields?.(result.projectionFields);
    handleFilterUpdate(result.filters);
    adopt(rawPipeline, result);
  };

  const handleImportPipeline = (pipeline: any[]) => {
    const result = convert(pipeline);
    const tree = result.filters;
    setNoBlockTree(false);
    setConversionError(null);
    setProjectionFields?.(tree ? result.projectionFields : []);
    if (tree) {
      adopt(pipeline, result);
    } else {
      clearConversion();
      setEditorMode("mongo");
      blocksStash.current = null;
      mongoTextInvalid.current = false;
    }
    handleFilterUpdate(tree ?? pipeline);
    dispatch(
      tree
        ? showNotification("Pipeline imported as blocks.")
        : showNotification(
            `Pipeline imported in the MongoDB editor: the blocks can't show it because ${result.error}.`,
            "warning",
          ),
    );
  };

  const handleSaveFilter = async (comment: string, setAsActive: boolean) => {
    const mongoQuery = generateMongoQuery();
    if (!mongoQuery || (Array.isArray(mongoQuery) && mongoQuery.length === 0)) {
      dispatch(showNotification("No valid MongoDB query to save", "error"));
      return false;
    }
    try {
      await saveNewVariables();
    } catch (err: any) {
      dispatch(
        showNotification(
          `Could not add the converted variables: ${err?.data?.message ?? "unknown error"}`,
          "error",
        ),
      );
      return false;
    }

    try {
      const currentFilters =
        localFilterData || contextFilters || filtersToRender;

      const lists: any = {
        variables: customVariables,
        listVariables: customListVariables,
        switchCases: customSwitchCases,
      };
      const defined = new Map<string, any>(
        VARIABLE_KINDS.flatMap((kind) =>
          lists[kind].map((v: any) => [v.name, { kind, v }]),
        ),
      );
      const variables: any = Object.fromEntries(
        VARIABLE_KINDS.map((kind) => [kind, []]),
      );
      const pending = isRawMongoPipeline(currentFilters)
        ? []
        : [[currentFilters, projectionFields]];
      while (pending.length) {
        const text = JSON.stringify(pending.pop());
        defined.forEach(({ kind, v }, name) => {
          const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
          if (!new RegExp(`(?<!\\w)${escaped}(?!\\w)`).test(text)) return;
          defined.delete(name);
          const { subFieldOptions, ...condition } = v.listCondition ?? {};
          const used = JSON.stringify(condition);
          const copy = subFieldOptions
            ? {
                ...v,
                listCondition: {
                  ...v.listCondition,
                  subFieldOptions: subFieldOptions.filter((o: any) =>
                    [o.value, o.label].some(
                      (x) => x != null && used.includes(JSON.stringify(x)),
                    ),
                  ),
                },
              }
            : v;
          variables[kind].push(copy);
          pending.push(copy);
        });
      }
      const versionData = {
        filters: currentFilters,
        projectionFields: projectionFields || [],
        variables,
      };

      const result: any = await updateGroupFilter({
        filter_id: filter.id,
        altdata: mongoQuery,
        filters: versionData,
        name: filter_v?.name,
        comment: comment || null,
        set_as_active: setAsActive,
      });
      if (!result.error) {
        dispatch(
          result.data?.switch_error
            ? showNotification(result.data.switch_error, "warning")
            : showNotification(
                result.data?.pending_switch
                  ? "Version saved. The filter switches to it once it passes validation."
                  : "Filter saved to boom database!",
              ),
        );
        setHasBeenModified(false);
        setShownFid(result.data?.fid ?? null);
        refetchFilterVersion();
        setShowAnnotationBuilder?.(false);
        setSaveOpen(false);
        return true;
      }
    } catch (err) {
      console.error("Error saving filter:", err);
      const errorMessage =
        (err as any)?.message ||
        "Failed to save filter to boom database. Please try again.";
      dispatch(showNotification(errorMessage, "error"));
    }
    return false;
  };

  const handleAddAnnotations = () => {
    if (onToggleAnnotationBuilder) {
      onToggleAnnotationBuilder();
    } else {
      navigate("/annotations");
    }
  };

  return (
    <Box
      sx={{
        display: "flex",
        flexDirection: "column",
        gap: 2,
        ...filterBuilderStyles.container,
        position: "relative",
        height: "100%",
      }}
    >
      <Box
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 2,
          mb: 2,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 2 }}>
          <Typography variant="h6">Filter Builder</Typography>
          {resolvedSurvey && brokerFilterTargetId() && (
            <Link
              href={`/brokers/${brokerFilterTargetId()}?tab=schema&survey=${resolvedSurvey}`}
              target="_blank"
              rel="noopener noreferrer"
              variant="body2"
            >
              Alert schema
            </Link>
          )}
          {filter && (
            <SegmentedControl
              value={editorMode}
              options={EDITOR_MODES}
              onChange={handleEditorModeChange}
            />
          )}
          {filter?.fv?.length > 0 && (
            <VersionSelect
              label="Version shown"
              value={displayedFid}
              versions={filter.fv}
              altdata={filter.altdata}
              activeFid={filter.active_fid}
              showActiveState
              minWidth="18rem"
              onChange={requestOpenVersion}
            />
          )}
        </Box>
        <Box sx={{ display: "flex", gap: 2 }}>
          <Tooltip
            describeChild
            title="Save the whole filter as a new version. It does not run on live alerts until that version is validated and activated."
          >
            <span>
              <Button
                type="button"
                data-testid="tour-filter-save"
                variant="contained"
                startIcon={
                  saving ? <CircularProgress size={16} /> : <SaveIcon />
                }
                onClick={() => setSaveOpen(true)}
                disabled={
                  saving || !queryReady || (!!rawPipeline && !hasBeenModified)
                }
              >
                {saving ? "Saving…" : "Save"}
              </Button>
            </span>
          </Tooltip>
          <Tooltip
            describeChild
            title={
              rawPipeline || mongoMode
                ? "Annotations can only be added to a filter built with blocks."
                : "Choose the values attached as annotations to each alert that passes this filter. They are saved with the filter when you click Save."
            }
          >
            <span>
              <Button
                type="button"
                variant="outlined"
                startIcon={<NoteIcon />}
                onClick={handleAddAnnotations}
                disabled={!!rawPipeline || mongoMode}
                sx={{
                  "&:hover": {
                    backgroundColor: "secondary.50",
                    borderColor: "secondary.main",
                  },
                }}
              >
                Add Annotations
              </Button>
            </span>
          </Tooltip>
          {!mongoMode && (
            <Tooltip
              describeChild
              title="Paste a MongoDB aggregation pipeline to replace what the builder shows. It becomes blocks when possible and is only saved when you click Save."
            >
              <Button
                type="button"
                variant="outlined"
                startIcon={<ContentPasteIcon />}
                onClick={() => setImportOpen(true)}
              >
                Import JSON
              </Button>
            </Tooltip>
          )}
          <Tooltip
            describeChild
            title={
              mongoMode
                ? queryReady
                  ? "Run this pipeline on past alerts to check which ones pass. Nothing is saved."
                  : "Write a valid MongoDB pipeline to test the filter."
                : queryReady
                  ? "See the MongoDB pipeline built from these blocks and run it on past alerts to check which ones pass. Nothing is saved."
                  : "Add at least one complete condition to test the filter."
            }
          >
            <span>
              <Button
                type="button"
                variant="outlined"
                startIcon={<CodeIcon />}
                onClick={handleShowMongoQuery}
                disabled={!queryReady}
                sx={{
                  borderColor: queryReady ? "primary.main" : undefined,
                  color: queryReady ? "primary.main" : undefined,
                  "&:hover": {
                    borderColor: queryReady ? "primary.dark" : undefined,
                    backgroundColor: queryReady ? "primary.50" : undefined,
                  },
                }}
              >
                Test/Preview filter output
              </Button>
            </span>
          </Tooltip>
        </Box>
      </Box>

      {!mongoMode && !rawPipeline && changedVariables.length > 0 && (
        <Alert severity="info">
          These shared variables changed since this version was saved. The
          filter keeps the definitions it was saved with; click one to use its
          new definition instead.
          <Box sx={{ display: "flex", flexWrap: "wrap", gap: 1, mt: 1 }}>
            {changedVariables.map((variable: any) => (
              <Chip
                key={variable.name}
                label={variable.name}
                icon={<UpdateIcon />}
                size="small"
                variant="outlined"
                color="info"
                onClick={() => takeSharedVariable(variable)}
              />
            ))}
          </Box>
        </Alert>
      )}

      {/* Filter Blocks */}
      <Box data-testid="tour-filter-blocks">
        {mongoMode ? (
          <MongoPipelineEditor
            key={loadedFid ?? "new"}
            pipeline={rawPipeline}
            onChange={(pipeline) => {
              mongoTextInvalid.current = pipeline === null;
              handleFilterUpdate(pipeline ?? []);
            }}
          />
        ) : schemaUnavailable ? (
          <Alert severity="warning">
            No filter schema is available for <strong>{resolvedSurvey}</strong>{" "}
            from this broker, so there are no fields to build conditions with.
            Filtering isn&apos;t supported for this survey yet.
          </Alert>
        ) : rawPipeline ? (
          <>
            <Alert severity="warning" sx={{ mb: 2 }}>
              {noBlockTree ? (
                <>
                  This version was saved without blocks
                  {conversionError
                    ? ` and the blocks can't show it because ${conversionError}`
                    : ""}
                  . Switch to MongoDB to edit it.
                  {lastEditableVersion && (
                    <>
                      {` Version ${shortFid(lastEditableVersion.fid)} is the most recent one that can still be edited as blocks: `}
                      <Link
                        component="button"
                        variant="body2"
                        onClick={() =>
                          requestOpenVersion(lastEditableVersion.fid)
                        }
                        sx={{ verticalAlign: "baseline" }}
                      >
                        open it in the builder
                      </Link>
                      .
                    </>
                  )}
                </>
              ) : (
                <>
                  The blocks can&apos;t show this pipeline
                  {conversionError ? ` because ${conversionError}` : ""}. Switch
                  to MongoDB to edit it.
                </>
              )}
            </Alert>
            <PipelineViewer
              pipeline={rawPipeline}
              showPipeline={showPipeline}
              setShowPipeline={setShowPipeline}
              pipelineView={pipelineView}
              setPipelineView={setPipelineView}
              expandedStages={expandedStages}
              handleStageToggle={handleStageToggle}
              handleCopy={handleCopy}
              handleCopyStage={handleCopyStage}
            />
          </>
        ) : filtersToRender && filtersToRender.length > 0 ? (
          filtersToRender.map((block: any, index: number) => {
            return (
              <BlockComponent
                key={block.id || index}
                block={block}
                parentBlockId={null}
                isRoot={index === 0}
                sentencePrefix="Keep alerts that"
                fieldOptionsList={fieldOptions}
                stickyBlockId={getMostNestedNonCollapsedBlock.blockId}
                localFilters={filtersToRender}
                setLocalFilters={handleFilterUpdate}
              />
            );
          })
        ) : (
          <Typography variant="body2" color="text.secondary">
            No filter blocks to display. Add conditions to get started.
          </Typography>
        )}
      </Box>

      {/* Dialogs */}
      <AddVariableDialog />
      <AddListConditionDialog />
      <AddSwitchDialog />
      <SaveBlockDialogMenu />
      <ImportPipelineDialog
        open={importOpen}
        onClose={() => setImportOpen(false)}
        onImport={handleImportPipeline}
      />
      <ConfirmDeletionDialog
        dialogOpen={pendingShowFid !== null}
        closeDialog={() => setPendingShowFid(null)}
        deleteFunction={() => pendingShowFid && openVersion(pendingShowFid)}
        resourceName="unsaved changes"
        message="Opening another version discards the changes that are not saved yet."
      />
      <SaveVersionDialog
        open={saveOpen}
        saving={saving}
        filter={filter}
        onClose={() => setSaveOpen(false)}
        onSave={handleSaveFilter}
      />
    </Box>
  );
};

export default FilterBuilderContent;
