export const sourceAnnotationLocation = (
  mode: "table" | "plot",
  search: URLSearchParams | string,
) => {
  const next = new URLSearchParams(search);
  next.delete("tab");
  next.set("view", "annotations");
  return {
    pathname: mode === "plot" ? "/source_statistics" : "/sources",
    search: next.toString(),
  };
};
