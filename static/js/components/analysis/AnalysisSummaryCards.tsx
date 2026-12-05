import { useGetAnalysesQuery } from "../../ducks/source";
import { useGetTaxonomiesQuery } from "../../ducks/taxonomies";
import AnalysisSummaryCard from "./AnalysisSummaryCard";
import ModelComparisonCard from "./ModelComparisonCard";
import {
  compareModels,
  latestSummaryCards,
  meterHistory,
  runHistory,
  taxonomyAncestors,
} from "./summaryCard";

// Summary cards of a source: one per analysis service that returned a `summary_card`,
// and a comparison of their classes when two or more carry a prediction.
const AnalysisSummaryCards = ({ obj_id }: { obj_id: string }) => {
  // Same arguments as AnalysisList, so both share one cached request.
  const { data: analyses } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: { objID: obj_id },
  });
  const { data: taxonomies } = useGetTaxonomiesQuery();
  const runs = ((analyses as any[]) ?? []).filter(
    (a: any) => a.obj_id === obj_id,
  );
  const cards = latestSummaryCards(runs);
  if (!cards.length) return null;
  const comparison = compareModels(
    cards,
    taxonomyAncestors(taxonomies as any[]),
  );
  const resourceUrl = `/source/${obj_id}`;

  return (
    <>
      {comparison && (
        <ModelComparisonCard
          comparison={comparison}
          resourceUrl={resourceUrl}
        />
      )}
      {cards.map(({ analysis, card }) => {
        // A service that sends its own heatmap keeps it.
        const history = card.blocks.some((b) => b.type === "heatmap")
          ? []
          : [
              runHistory(runs, { analysis, card }),
              meterHistory(runs, { analysis, card }),
            ].filter((b) => b !== null);
        return (
          <AnalysisSummaryCard
            key={analysis.id}
            card={
              history.length
                ? { ...card, blocks: [...card.blocks, ...history] }
                : card
            }
            analysis={analysis}
            detailsUrl={`${resourceUrl}/analysis/${analysis.id}`}
          />
        );
      })}
    </>
  );
};

export default AnalysisSummaryCards;
