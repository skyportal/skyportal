export const STATUS_FILTERS = [
  { label: "Completed", status: "complete", color: "success.main" },
  { label: "Submitted", status: "submitted", color: "primary.main" },
  { label: "Pending", status: "pending", color: "warning.main" },
  { label: "Failed", status: "failed", color: "error.main" },
  { label: "Deleted", status: "deleted", color: "text.secondary" },
];

export const statusColor = (status: string) => {
  if (/fail|reject|error|throttl/i.test(status)) return "error";
  if (/complete|committed/i.test(status)) return "success";
  if (/submitted/i.test(status)) return "primary";
  if (/pending|running/i.test(status)) return "warning";
  return "default";
};

const STATUS_CATEGORIES: [string, RegExp][] = [
  ["failed", /fail|reject|error|throttl/i],
  ["deleted", /deleted/i],
  ["complete", /complete|committed/i],
  ["submitted", /submitted/i],
  ["pending", /pending/i],
];

export const statusCategory = (status: string) =>
  STATUS_CATEGORIES.find(([, pattern]) => pattern.test(status))?.[0] ?? "other";
