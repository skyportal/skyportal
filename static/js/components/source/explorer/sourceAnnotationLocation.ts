export const sourceAnnotationLocation = (
  mode: "table" | "plot",
  search: string,
) => {
  const next = new URLSearchParams(search);
  next.set("view", "annotations");
  return {
    pathname: mode === "plot" ? "/source_statistics" : "/sources",
    search: next.toString(),
  };
};
