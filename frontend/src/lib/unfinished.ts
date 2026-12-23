/**
 * How often a page reads work that is still going on, even while the live
 * connection is open: the server finds out who a connection is for only every
 * few minutes, so someone let in since the page opened hears nothing till then.
 */
export const UNFINISHED_MS = 30_000;

/** A `refetchInterval` that reads again only while what is shown is unfinished. */
export function readWhile(unfinished: boolean | undefined): number | false {
  return unfinished === true ? UNFINISHED_MS : false;
}
