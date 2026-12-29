// Runs in the worker before Pyodide loads. Python there can reach every
// JavaScript global and the browser sends the session cookie with its requests,
// so requests are cut down to reads of the public API and the Pyodide files.
// It keeps its own references to the built-ins it needs: a cell can replace
// the ones it sees.
export const WORKER_GUARD = String.raw`
function installGuard(scope, apiOrigin, pyodideUrl) {
  const apply = Reflect.apply;
  const define = Object.defineProperty;
  const describe = Object.getOwnPropertyDescriptor;
  const parentOf = Object.getPrototypeOf;
  const NativeURL = scope.URL;
  const NativeError = scope.Error;
  const NativePromise = scope.Promise;
  const read = (name) => describe(NativeURL.prototype, name).get;
  const hrefOf = read("href");
  const originOf = read("origin");
  const pathOf = read("pathname");
  const startsWith = String.prototype.startsWith;
  const begins = (text, prefix) => apply(startsWith, text, [prefix]);

  const allowed = (input) => {
    const url = new NativeURL(String(input), apiOrigin + "/");
    const href = apply(hrefOf, url, []);
    if (begins(href, pyodideUrl)) return href;
    const path = apply(pathOf, url, []);
    if (
      apply(originOf, url, []) === apiOrigin &&
      begins(path, "/api/") &&
      !begins(path, "/api/internal/")
    ) {
      return href;
    }
    throw new NativeError("Notebook cells can only read the SkyPortal API: " + href);
  };

  // A global can be defined on the scope or on a prototype of it.
  const replace = (name, value) => {
    const locked = { value, writable: false, configurable: false, enumerable: true };
    for (let owner = scope; owner; owner = parentOf(owner)) {
      if (describe(owner, name)) define(owner, name, locked);
    }
    if (!describe(scope, name)) define(scope, name, locked);
  };

  const nativeFetch = scope.fetch;
  replace("fetch", (input, init) => {
    try {
      const options = { __proto__: null, method: "GET", credentials: "same-origin" };
      if (init && init.integrity) options.integrity = init.integrity;
      return apply(nativeFetch, scope, [allowed(input), options]);
    } catch (error) {
      return new NativePromise((_, reject) => reject(error));
    }
  });

  const xhr = scope.XMLHttpRequest.prototype;
  const nativeOpen = xhr.open;
  define(xhr, "open", {
    value: function (method, url, async) {
      if (String(method) !== "GET") {
        throw new NativeError("Notebook cells can only read the SkyPortal API.");
      }
      return apply(nativeOpen, this, ["GET", allowed(url), async !== false]);
    },
    writable: false,
    configurable: false,
  });

  const nativeImport = scope.importScripts;
  replace("importScripts", (url) => {
    const href = allowed(url);
    if (!begins(href, pyodideUrl)) throw new NativeError("Cannot import " + href);
    return apply(nativeImport, scope, [href]);
  });

  // Each would bring an unguarded scope or another way out.
  for (const name of [
    "Worker",
    "SharedWorker",
    "WebSocket",
    "WebSocketStream",
    "WebTransport",
    "EventSource",
    "caches",
  ]) {
    replace(name, undefined);
  }
}
`;

// Enforced by the browser, also on requests the guard cannot hook (import()).
export const workerPolicy = (origin: string, pyodideUrl: string) =>
  [
    "default-src 'none'",
    "worker-src blob:",
    `script-src blob: ${pyodideUrl} 'wasm-unsafe-eval'`,
    `connect-src ${origin}/api/ ${pyodideUrl}`,
  ].join("; ");
