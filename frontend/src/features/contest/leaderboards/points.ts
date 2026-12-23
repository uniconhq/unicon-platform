import type { Leaderboard, LeaderboardCell as Cell } from '@/api/schema';

/** A task's points on one leaderboard of the viewer's standing. */
export type TaskPoints = {
  leaderboard: string;
  number: string;
  decimals: number | undefined;
  /** The most the column can show, which the server tells organisers alone. */
  most: string | null;
};

/**
 * A task's points on the viewer's standing: one per leaderboard, from the
 * cell that counted this task alone. A total over several tasks counts each
 * of them, so it is no one task's points.
 */
export function taskPoints(
  task: string,
  standing: readonly Leaderboard[],
): TaskPoints[] {
  const found: TaskPoints[] = [];
  for (const leaderboard of standing) {
    for (const row of leaderboard.rows) {
      const cell = row.cells.find((item) => !item.hidden && alone(item, task));
      if (cell === undefined || cell.number === null) continue;
      const header = leaderboard.headers.find((item) => item.name === cell.column);
      found.push({
        leaderboard: leaderboard.key,
        number: cell.number,
        decimals: header?.decimals ?? undefined,
        most: header?.at_most ?? null,
      });
      break;
    }
  }
  return found;
}

function alone(cell: Cell, task: string): boolean {
  const counted = cell.counted ?? [];
  return (
    cell.number !== null &&
    counted.length > 0 &&
    counted.every((item) => item.task === task)
  );
}
