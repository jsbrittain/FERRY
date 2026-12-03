/**
 * Whole minutes between a timestamp and now, or null when unparseable.
 *
 * Used to put a number on "waiting": an in-progress build or check that never
 * finishes should at least say how long it has been in that state, so a stuck
 * worker is visible rather than merely quiet.
 */
export function minutesSince(
  timestamp: string,
  now: number = Date.now(),
): number | null {
  const then = Date.parse(timestamp);
  if (Number.isNaN(then)) return null;
  return Math.max(0, Math.floor((now - then) / 60_000));
}

/** Elapsed label for a waiting state: "" under two minutes, else " (N min)". */
export function waitingSuffix(timestamp: string): string {
  const minutes = minutesSince(timestamp);
  if (minutes === null || minutes < 2) return "";
  return ` (${minutes} min)`;
}
