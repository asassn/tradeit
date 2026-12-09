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

/** "27 November", for a heading: no weekday, read as a calendar day. */
export function longDay(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y!, m! - 1, d!).toLocaleDateString("en-GB", { day: "numeric", month: "long" });
}
