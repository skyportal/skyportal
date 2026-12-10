import { expect, test } from "bun:test";

import { sourceAnnotationLocation } from "./sourceAnnotationLocation";

test("forwards a legacy plot link with its annotation query", () => {
  const filters = JSON.stringify([
    { column: "default.tE", op: ">", value: 100 },
  ]);
  const legacy = new URLSearchParams({
    tab: "plot",
    filters,
    columns: "obj_id,l,b",
    x: "l",
    y: "b",
  });

  const destination = sourceAnnotationLocation("plot", legacy);
  const params = new URLSearchParams(destination.search);

  expect(destination.pathname).toBe("/source_statistics");
  expect(params.get("view")).toBe("annotations");
  expect(params.get("filters")).toBe(filters);
  expect(params.get("columns")).toBe("obj_id,l,b");
  expect(params.get("x")).toBe("l");
  expect(params.has("tab")).toBe(false);
  expect(legacy.get("tab")).toBe("plot");
});

test("returns from the annotation plot to the filtered Sources view", () => {
  const destination = sourceAnnotationLocation(
    "table",
    "view=annotations&columns=obj_id%2Cdefault.tE",
  );
  expect(destination.pathname).toBe("/sources");
  expect(new URLSearchParams(destination.search).get("columns")).toBe(
    "obj_id,default.tE",
  );
});
