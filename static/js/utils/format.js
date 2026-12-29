export const capitalize = (s) =>
  s && s.length > 0 ? s[0].toUpperCase() + s.slice(1) : "";

/**
 * Return a label for a user formatted as:
 *  - "First_name Last_name" if available, otherwise "username"
 *  - Username is appended as " (username)" if alwaysShowUsername = true
 *  - Affiliations are appended as " (Aff1, Aff2)" if showAffiliations = true
 *  - Email is appended as " (email)" if showEmail = true
 *  - Bots are displayed by their username only
 *
 * Examples:
 *  userLabel(user) => "First_name Last_name"
 *  userLabel(user, true, true, true) => "First_name Last_name (username) (email) (Aff1, Aff2)"
 */
export const userLabel = (
  user,
  alwaysShowUsername = false,
  showAffiliations = false,
  showEmail = false,
) => {
  if (!user) return "...";

  const { username, first_name, last_name, affiliations = [], is_bot } = user;
  if (is_bot) return username;

  let affiliationsLabel = "";
  if (showAffiliations && affiliations.length) {
    const formattedAffiliations = affiliations
      .filter(Boolean)
      .map(capitalize)
      .sort();

    affiliationsLabel = formattedAffiliations.length
      ? ` (${formattedAffiliations.join(", ")})`
      : "";
  }

  let usernameLabel = alwaysShowUsername ? ` (${username})` : "";
  let emailLabel =
    showEmail && user.contact_email ? ` (${user.contact_email})` : "";

  if (!first_name || !last_name)
    return `${username}${emailLabel}${affiliationsLabel}`;
  return `${capitalize(first_name)} ${capitalize(
    last_name,
  )}${usernameLabel}${emailLabel}${affiliationsLabel}`;
};

const userSortKey = ({ username, first_name, last_name, is_bot }) =>
  !is_bot && first_name && last_name ? `${last_name} ${first_name}` : username;

export const compareUsersByLastName = (a, b) =>
  userSortKey(a).localeCompare(userSortKey(b), undefined, {
    sensitivity: "base",
  });

/**
 * Return a label for an instrument formatted as "Telescope / Instrument".
 *
 * Example:
 *  instrumentLabel(instrument, telescopes) => "Palomar 60-inch / SEDM"
 */
export const instrumentLabel = (instrument, telescopes) =>
  `${telescopes.find(({ id }) => id === instrument?.telescope_id)?.name} / ${
    instrument?.name
  }`;

/**
 * Return a label for an allocation formatted as "Telescope / Instrument - Group (PI name)".
 *
 * Example:
 *  allocationLabel(allocation, instruments, telescopes, groups) => "Palomar 60-inch / SEDM - Program A (PI Jane Doe)"
 */
export const allocationLabel = (allocation, instruments, telescopes, groups) =>
  `${instrumentLabel(
    instruments.find(({ id }) => id === allocation.instrument_id),
    telescopes,
  )} - ${groups.find(({ id }) => id === allocation.group_id)?.name} (PI ${
    allocation.pi
  })`;

export const statusMessageSummary = (message) => {
  const lines = (message ?? "")
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => /[A-Za-z0-9]/.test(line));
  if (lines.length <= 1) return lines[0] ?? "";
  const last = lines[lines.length - 1];
  return lines[0].endsWith(":") && !lines[0].startsWith("Traceback")
    ? `${lines[0]} ${last}`
    : last;
};

/**
 * Return a duration in seconds as its largest fitting unit.
 *
 * Examples:
 *  formatDuration(32) => "32 s"
 *  formatDuration(5400) => "1.5 h"
 */
export const formatDuration = (seconds) => {
  if (seconds == null) return "";
  const [size, unit] = [
    [86400, "d"],
    [3600, "h"],
    [60, "min"],
  ].find(([unitSize]) => seconds >= unitSize) ?? [1, "s"];
  const value = seconds / size;
  return `${value < 10 && size > 1 ? Number(value.toFixed(1)) : Math.round(value)} ${unit}`;
};
