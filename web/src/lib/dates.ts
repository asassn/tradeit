/** "Fri 27 Nov 2026", as the answers write it, read as a calendar day so no time zone moves it. */
export function sessionDay(iso: string, year = true): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString("en-GB", {
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(year ? { year: "numeric" } : {}),
  });
}

/** "14 Aug 2026", where the weekday adds nothing. */
export function plainDay(iso: string): string {
  const [y, m, d] = iso.slice(0, 10).split("-").map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

/** "27 November", for a heading: no weekday, read as a calendar day. */
export function longDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
}

/**
 * "Fri 11 Dec, 4:36 pm ET": an instant in the market's own time, whatever zone
 * the reader is in. `day` alone is for an instant known only to the day. The
 * year is added when it is not `beside`'s, so a list that reaches back past
 * New Year never shows two Decembers as one.
 */
export function marketTime(iso: string, only?: "day", beside?: string): string {
  const at = new Date(iso);
  const zone = { timeZone: "America/New_York" } as const;
  const year = (d: Date) => d.toLocaleDateString("en-US", { ...zone, year: "numeric" });
  const day = at.toLocaleDateString("en-GB", {
    ...zone,
    weekday: "short",
    day: "numeric",
    month: "short",
    ...(beside && year(new Date(beside)) !== year(at) ? { year: "numeric" } : {}),
  });
  if (only === "day") return day;
  const time = at
    .toLocaleTimeString("en-US", { ...zone, hour: "numeric", minute: "2-digit" })
    .replace(/\s/g, " ")
    .toLowerCase();
  return `${day}, ${time} ET`;
}
