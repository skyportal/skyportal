import { expect, test } from "bun:test";

import { sourceAnnotationLocation } from "./sourceAnnotationLocation";

test("opens Source Statistics with the Sources view filters", () => {
  const filters = JSON.stringify([
    { column: "default.tE", op: ">", value: 100 },
  ]);
  const query = new URLSearchParams({
    filters,
    columns: "obj_id,l,b",
    x: "l",
    y: "b",
  });

  const destination = sourceAnnotationLocation("plot", query.toString());
  const params = new URLSearchParams(destination.search);

  expect(destination.pathname).toBe("/source_statistics");
  expect(params.get("view")).toBe("annotations");
  expect(params.get("filters")).toBe(filters);
  expect(params.get("columns")).toBe("obj_id,l,b");
  expect(params.get("x")).toBe("l");
  expect(params.get("y")).toBe("b");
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
