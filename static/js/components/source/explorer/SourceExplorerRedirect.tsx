import { Navigate, useSearchParams } from "react-router-dom";

import { sourceAnnotationLocation } from "./sourceAnnotationLocation";

const SourceExplorerRedirect = () => {
  const [searchParams] = useSearchParams();
  const mode = searchParams.get("tab") === "plot" ? "plot" : "table";
  return <Navigate replace to={sourceAnnotationLocation(mode, searchParams)} />;
};

export default SourceExplorerRedirect;
