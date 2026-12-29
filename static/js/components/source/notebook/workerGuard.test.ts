import { beforeEach, describe, expect, it } from "bun:test";

import { WORKER_GUARD } from "./workerGuard";

const HOST = "https://fritz.science";
const PYODIDE = "https://cdn.example/pyodide/";

const installGuard = new Function(
  "scope",
  "origin",
  "pyodide",
  `${WORKER_GUARD}; installGuard(scope, origin, pyodide);`,
);

let sent: { method: unknown; url: string }[];
let scope: any;

beforeEach(() => {
  sent = [];
  class XHR {
    open(method: string, url: string) {
      sent.push({ method, url });
    }
  }
  // In a browser these sit on a prototype of the worker's global.
  const parent = {
    fetch: async (url: string, init: any) => {
      sent.push({ method: init.method, url });
    },
    importScripts: (url: string) => sent.push({ method: "import", url }),
  };
  scope = Object.assign(Object.create(parent), {
    URL,
    Error,
    Promise,
    XMLHttpRequest: XHR,
    Worker: class {},
    WebSocket: class {},
  });
  installGuard(scope, HOST, PYODIDE);
});

describe("worker guard", () => {
  it("lets cells read the API and load Python", async () => {
    await scope.fetch("/api/sources/a");
    await scope.fetch(`${PYODIDE}numpy.whl`);
    new scope.XMLHttpRequest().open("GET", `${HOST}/api/obj/analysis`, false);
    scope.importScripts(`${PYODIDE}pyodide.js`);
    expect(sent.map(({ url }) => url)).toEqual([
      `${HOST}/api/sources/a`,
      `${PYODIDE}numpy.whl`,
      `${HOST}/api/obj/analysis`,
      `${PYODIDE}pyodide.js`,
    ]);
  });

  it("refuses writes", async () => {
    await scope.fetch("/api/sources/a", { method: "DELETE" });
    expect(sent).toEqual([{ method: "GET", url: `${HOST}/api/sources/a` }]);
    for (const method of ["POST", "delete", "PATCH"]) {
      expect(() =>
        new scope.XMLHttpRequest().open(method, "/api/sources/a"),
      ).toThrow();
    }
  });

  it.each([
    "/api/internal/profile",
    "/api/x/../internal/tokens",
    "/become_user/1",
    "https://elsewhere.example/api/sources",
    "https://fritz.science.elsewhere.example/api/sources",
  ])("refuses %s", async (url) => {
    expect(scope.fetch(url)).rejects.toThrow();
    expect(() => new scope.XMLHttpRequest().open("GET", url)).toThrow();
    expect(() => scope.importScripts(url)).toThrow();
    expect(sent).toEqual([]);
  });

  it("cannot be undone from a cell", () => {
    expect(() => {
      "use strict";
      scope.XMLHttpRequest.prototype.open = () => {};
    }).toThrow();
    expect(Reflect.deleteProperty(scope, "fetch")).toBe(false);
    expect(Object.getPrototypeOf(scope).fetch).toBe(scope.fetch);
    expect(scope.Worker).toBeUndefined();
    expect(scope.WebSocket).toBeUndefined();
  });
});
