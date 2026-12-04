import { useGetAnalysesQuery } from "../../ducks/source";
import AnalysisSummaryCard from "./AnalysisSummaryCard";
import { latestSummaryCards } from "./summaryCard";

// Summary cards of a source: one per analysis service that returned a `summary_card`.
const AnalysisSummaryCards = ({ obj_id }: { obj_id: string }) => {
  // Same arguments as AnalysisList, so both share one cached request.
  const { data: analyses } = useGetAnalysesQuery({
    analysis_resource_type: "obj",
    params: { objID: obj_id },
  });
  const cards = latestSummaryCards(
    ((analyses as any[]) ?? []).filter((a: any) => a.obj_id === obj_id),
  );
  if (!cards.length) return null;
  const resourceUrl = `/source/${obj_id}`;

  return (
    <>
      {cards.map(({ analysis, card }) => (
        <AnalysisSummaryCard
          key={analysis.id}
          card={card}
          analysis={analysis}
          detailsUrl={`${resourceUrl}/analysis/${analysis.id}`}
        />
      ))}
    </>
  );
};

export default AnalysisSummaryCards;
