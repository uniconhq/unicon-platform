import type {
  Header,
  Leaderboard,
  LeaderboardCell as Cell,
  LeaderboardRow as Row,
} from '@/api/schema';

export function header(name: string, over: Partial<Header> = {}): Header {
  return {
    name,
    decimals: null,
    at_least: null,
    at_most: null,
    self_reported: [],
    ...over,
  };
}

export function cell(column: string, over: Partial<Cell> = {}): Cell {
  return {
    column,
    number: null,
    text: null,
    outcome: null,
    hidden: false,
    counted: null,
    waiting: null,
    ...over,
  };
}

export function row(name: string, over: Partial<Row> = {}): Row {
  return {
    place: null,
    grading: null,
    frozen: 0,
    contestant: { id: name, name },
    cells: [],
    ...over,
  };
}

export function leaderboard(over: Partial<Leaderboard> = {}): Leaderboard {
  return {
    key: 'gradebook',
    title: 'Gradebook',
    audience: { who: 'contestants', rows: 'all' },
    headers: [header('points')],
    sort: [{ column: 'points', way: 'desc' }],
    dropped: [],
    frozen_from: null,
    rows: [],
    as_organiser: false,
    ...over,
  };
}
