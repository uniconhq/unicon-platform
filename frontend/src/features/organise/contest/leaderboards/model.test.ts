import { describe, expect, it } from 'vitest';
import { checked } from '@/test/formulas';
import type { FormulaAnswer } from '../../formula/check';
import { copyOf, type Values } from '../../shared/values';
import {
  audienceSentence,
  blankLeaderboard,
  leaderboardScope,
  commit,
  givenValues,
  hourBefore,
  keyFromName,
  previewRows,
  readLeaderboards,
  withLeaderboardName,
  withColumnLine,
  writeFreeze,
  writeLeaderboards,
  type LeaderboardDraft,
  type FreezeDraft,
  type LeaderboardsAndFreeze,
} from './model';

const NONE: ReadonlyMap<string, FormulaAnswer> = new Map();

/** The server's answer for `text` at the place `at`, with `tree`. */
function answer(text: string, tree: unknown, at = 'here'): FormulaAnswer {
  return { ...checked(text, { tree }), text, at };
}

const CONTEST: Values = {
  name: 'Spring',
  start: '2030-10-01T09:00:00Z',
  end: '2030-10-01T14:00:00Z',
  tasks: [{ id: 'islands' }],
};

const OFF: FreezeDraft = {
  locked: false,
  on: false,
  from: '',
  untilManager: true,
  until: '',
};

function read(values: Values): LeaderboardsAndFreeze {
  const draft = readLeaderboards(values);
  if (draft === null) throw new Error('the leaderboards do not read');
  return draft;
}

function leaderboard(
  over: Partial<LeaderboardDraft> & Pick<LeaderboardDraft, 'key'>,
): LeaderboardDraft {
  return {
    id: over.key,
    title: '',
    saved: true,
    who: 'organisers',
    rows: 'all',
    top: '10',
    columns: [{ key: 'c', name: 'points', text: '1', tree: '1', built: '1' }],
    sort: [{ name: 'points', way: 'desc' }],
    display: [{ name: 'points', decimals: '' }],
    ...over,
  };
}

/** The values a save of `after` over `values`, read as `before`, sends, as the server takes them. */
function saved(
  values: Values,
  after: LeaderboardsAndFreeze,
  before: LeaderboardsAndFreeze = read(values),
): Values {
  const fresh = copyOf(values);
  writeLeaderboards(fresh, before, after);
  writeFreeze(fresh, before, after);
  return JSON.parse(JSON.stringify(fresh)) as Values;
}

describe('leaderboards written into the values', () => {
  it('writes and reads a column with decimals', () => {
    const next = commit(
      {
        leaderboards: [
          leaderboard({
            key: 'standings',
            display: [{ name: 'points', decimals: '2' }],
          }),
        ],
        freeze: OFF,
      },
      NONE,
    );
    const values = saved(CONTEST, next);
    expect(values['leaderboards']).toEqual([
      {
        key: 'standings',
        columns: [{ name: 'points', formula: 1 }],
        sort: [{ points: 'desc' }],
        display: [{ points: { decimals: 2 } }],
      },
    ]);
    expect(read(values).leaderboards[0]?.display).toEqual([
      { name: 'points', decimals: '2' },
    ]);
  });

  it('writes the gradebook, the olympiad, ICPC and a freeze', () => {
    const end = new Date('2030-10-01T14:00:00Z').getTime();
    const from = hourBefore('2030-10-01T14:00:00Z');
    const next = commit(
      {
        leaderboards: [
          leaderboard({
            key: 'gradebook',
            title: 'Course gradebook',
            who: 'contestants',
            rows: 'own',
          }),
          leaderboard({ key: 'olympiad', title: 'Olympiad', who: 'everyone' }),
          leaderboard({
            key: 'icpc',
            title: 'ICPC',
            who: 'everyone',
            rows: 'top',
            top: '3',
            columns: [
              { key: 's', name: 'solved', text: '1', tree: '1', built: '1' },
              { key: 'p', name: 'penalty', text: '1', tree: '1', built: '1' },
            ],
            sort: [
              { name: 'solved', way: 'desc' },
              { name: 'penalty', way: 'asc' },
            ],
            display: [],
          }),
        ],
        freeze: { locked: false, on: true, from, untilManager: true, until: '' },
      },
      NONE,
    );
    const values = saved(CONTEST, next);
    const [gradebook, olympiad, icpc] = values['leaderboards'] as Values[];
    expect(gradebook).toMatchObject({
      key: 'gradebook',
      title: 'Course gradebook',
      audience: { who: 'contestants', rows: 'own' },
    });
    expect(olympiad).toMatchObject({
      title: 'Olympiad',
      audience: { who: 'everyone' },
    });
    expect(icpc).toEqual({
      key: 'icpc',
      title: 'ICPC',
      audience: { who: 'everyone', rows: 3 },
      columns: [
        { name: 'solved', formula: 1 },
        { name: 'penalty', formula: 1 },
      ],
      sort: [{ solved: 'desc' }, { penalty: 'asc' }],
    });
    const freeze = values['freeze'] as Values;
    expect(freeze['until']).toBe('organisers');
    expect(new Date(freeze['from'] as string).getTime()).toBe(end - 60 * 60 * 1000);
  });

  it('keeps a leaderboard left as it was as read and a key the form does not edit, and renames a leaderboard and a column in place', () => {
    const values: Values = {
      ...CONTEST,
      leaderboards: [
        {
          key: 'gradebook',
          audience: { who: 'organisers' },
          columns: [
            { name: 'points', formula: 1 },
            { name: 'bonus', formula: 2 },
          ],
          sort: [{ points: 'desc' }],
          colour: 'red',
        },
        { key: 'olympiad', columns: [{ name: 'total', formula: 3 }] },
      ],
    };
    const before = read(values);
    const [gradebook, olympiad] = before.leaderboards;
    if (gradebook === undefined || olympiad === undefined)
      throw new Error('no leaderboards');
    const after = {
      ...before,
      leaderboards: [
        {
          ...gradebook,
          columns: gradebook.columns.map((column) =>
            column.name === 'points' ? { ...column, name: 'score' } : column,
          ),
          sort: [{ name: 'score', way: 'desc' as const }],
        },
        { ...olympiad, key: 'olympiad_2026' },
      ],
    };
    expect(saved(values, after, before)['leaderboards']).toEqual([
      {
        key: 'gradebook',
        audience: { who: 'organisers' },
        columns: [
          { name: 'score', formula: 1 },
          { name: 'bonus', formula: 2 },
        ],
        colour: 'red',
        sort: [{ score: 'desc' }],
      },
      { key: 'olympiad_2026', columns: [{ name: 'total', formula: 3 }] },
    ]);
    const renamed = {
      ...before,
      leaderboards: [gradebook, { ...olympiad, title: 'Olympiad' }],
    };
    expect((saved(values, renamed, before)['leaderboards'] as Values[])[0]).toEqual(
      (values['leaderboards'] as Values[])[0],
    );
  });

  it('removes the leaderboards once the last one goes, and leaves the values be when nothing changed', () => {
    const values: Values = {
      ...CONTEST,
      leaderboards: [{ key: 'one', columns: [{ name: 'points', formula: 1 }] }],
    };
    const before = read(values);
    expect(saved(values, { ...before, leaderboards: [] }, before)).toEqual(CONTEST);
    expect(saved(values, before, before)).toEqual(values);
  });

  it('sends a column with no name or no formula, and a freeze with no times, as they are', () => {
    const values = saved(CONTEST, {
      leaderboards: [
        leaderboard({
          key: 'a',
          columns: [
            { key: 'x', name: '', text: '1', tree: '1', built: '1' },
            { key: 'y', name: 'rest', text: '', tree: null, built: '' },
            { key: 'z', name: 'rest', text: '2', tree: '2', built: '2' },
          ],
          sort: [],
          display: [],
        }),
        leaderboard({ key: 'a' }),
      ],
      freeze: { ...OFF, on: true, untilManager: false },
    });
    const [first, second] = values['leaderboards'] as Values[];
    expect(first?.['columns']).toEqual([
      { name: '', formula: 1 },
      { name: 'rest' },
      { name: 'rest', formula: 2 },
    ]);
    expect(second?.['key']).toBe('a');
    expect(values['freeze']).toEqual({});
  });

  it('reads leaderboards or columns not given as named lists as unreadable', () => {
    expect(readLeaderboards({ leaderboards: { a: { columns: {} } } })).toBeNull();
    expect(
      readLeaderboards({ leaderboards: [{ key: 'a', columns: { points: 1 } }] }),
    ).toBeNull();
    expect(readLeaderboards({ name: 'Spring' })?.leaderboards).toEqual([]);
  });
});

/**
 * Unicon's Kaggle contest (its `tests/services/test_examples.py`): the
 * task house-prices and its public and private leaderboards.
 */
const KAGGLE: Values = {
  name: 'Kaggle',
  tasks: [{ id: 'house-prices', marks: 2 }],
  leaderboards: [
    {
      key: 'public_leaderboard',
      title: 'Public',
      audience: { who: 'everyone' },
      columns: [
        {
          name: 'pub',
          formula: {
            block: 'lowest',
            from: { results: 'house-prices' },
            by: { value: ['house-prices', 'public'] },
            missing: 'skip',
          },
        },
        { name: 'public', formula: { value: [{ column: 'pub' }, 'public'] } },
        { name: 'public_at', formula: { value: [{ column: 'pub' }, 'seconds'] } },
      ],
      sort: [{ public: 'asc' }, { public_at: 'asc' }],
      display: ['public', 'public_at'],
    },
    {
      key: 'private_leaderboard',
      title: 'Private',
      audience: { who: 'everyone' },
      columns: [
        {
          name: 'pick',
          formula: {
            block: 'otherwise',
            of: [
              {
                block: 'lowest',
                from: { results: 'house-prices' },
                by: { value: ['house-prices', 'private'] },
                where: { value: ['house-prices', 'marked'] },
                missing: 'skip',
              },
              {
                block: 'lowest',
                from: { results: 'house-prices' },
                by: { value: ['house-prices', 'public'] },
                missing: 'skip',
              },
            ],
          },
        },
        { name: 'private', formula: { value: [{ column: 'pick' }, 'private'] } },
        { name: 'at', formula: { value: [{ column: 'pick' }, 'seconds'] } },
      ],
      sort: [{ private: 'asc' }, { at: 'asc' }],
      display: ['private', 'at'],
    },
  ],
};

describe('a stored column', () => {
  it('reads with the server’s line for it, by its leaderboard and its name', () => {
    const draft = readLeaderboards(KAGGLE, {
      public_leaderboard: {
        pub: 'lowest(house_prices, house_prices.public, missing: skip)',
      },
    });
    const [pub, priv] = draft?.leaderboards ?? [];
    expect(pub?.columns.map((column) => column.text)).toEqual([
      'lowest(house_prices, house_prices.public, missing: skip)',
      '',
      '',
    ]);
    expect(pub?.columns[0]?.built).toBe(pub?.columns[0]?.text);
    expect(priv?.columns.map((column) => column.text)).toEqual(['', '', '']);
  });

  it('saves the tree it was read with while its line is as read, whatever the server answers', () => {
    const odd = { block: 'max', of: ['1', '2'], colour: 'red' };
    const one = leaderboard({
      key: 'one',
      columns: [
        { key: 'c', name: 'points', text: 'max(1, 2)', tree: odd, built: 'max(1, 2)' },
      ],
    });
    const next = commit(
      { leaderboards: [one], freeze: OFF },
      new Map([['c', answer('max(1, 2)', { block: 'max', of: [1, 2] })]]),
    );
    expect(next.leaderboards[0]?.columns[0]?.tree).toEqual(odd);
  });
});

describe('an edited column', () => {
  const edited = (text: string) =>
    withColumnLine(
      { key: 'c', name: 'points', text: '1', tree: '1', built: '1' },
      text,
    );

  it('takes the server’s answer for its line as it stands, and again once its place changes', () => {
    const text = 'best_run + rival_standings.top_score';
    const column = edited(text);
    const tree = {
      block: 'add',
      of: [{ column: 'best-run' }, { column: ['rival-standings', 'top-score'] }],
    };
    const draft = {
      leaderboards: [leaderboard({ key: 'one', columns: [column] })],
      freeze: OFF,
    };
    const early = commit(draft, new Map([['c', answer('best_run +', null)]]));
    expect(early.leaderboards[0]?.columns[0]).toBe(column);
    const next = commit(draft, new Map([['c', answer(text, tree)]]));
    expect(next.leaderboards[0]?.columns[0]).toMatchObject({
      tree,
      built: text,
      at: 'here',
    });
    const moved = commit(
      next,
      new Map([['c', answer(text, { column: 'best-run' }, 'there')]]),
    );
    expect(moved.leaderboards[0]?.columns[0]).toMatchObject({
      tree: { column: 'best-run' },
      at: 'there',
    });
  });

  it('has no tree once emptied', () => {
    const column = edited('');
    expect(column.tree).toBeNull();
  });
});

describe('what a leaderboard’s formula may name', () => {
  it('colours a column of its own or another leaderboard by what the server says it gives', () => {
    const own = leaderboard({
      key: 'one',
      columns: [
        { key: 'a', name: 'last', text: 'latest(islands)', tree: null, built: '' },
        { key: 'b', name: 'medal', text: '"gold"', tree: null, built: '' },
      ],
    });
    const other = leaderboard({ key: 'round-two' });
    const scope = leaderboardScope(
      own,
      [own, other],
      ['islands'],
      { islands: [{ name: 'medal', text: true }] },
      ['seconds'],
      { last: 'submission', medal: 'text', 'round-two.points': 'text' },
    );
    expect(scope.picks).toEqual(['last']);
    expect(scope.texts).toEqual(['medal', 'round_two.points', 'islands.medal']);
    expect(scope.each).toEqual(['islands.medal', 'islands.seconds']);
    expect(scope.real).toEqual({
      round_two: 'round-two',
      'round_two.points': 'round-two.points',
    });
  });
});

describe('a preview cut', () => {
  const rows = [
    { place: 1, contestant: { id: 'a' } },
    { place: 2, contestant: { id: 'b' } },
    { place: 3, contestant: { id: 'c' } },
    { place: 3, contestant: { id: 'd' } },
    { place: 5, contestant: { id: 'e' } },
  ];

  it('keeps the tie at the cut and the contestant’s own row, and drops the place on their row alone', () => {
    expect(previewRows(rows, 'e', 'top', 3).map((row) => row.contestant.id)).toEqual([
      'a',
      'b',
      'c',
      'd',
      'e',
    ]);
    expect(previewRows(rows, 'c', 'own', 3)).toEqual([
      { place: null, contestant: { id: 'c' } },
    ]);
  });
});

describe('the values a task gives', () => {
  it('is none for a task whose request names no values', () => {
    expect(givenValues({ name: 'Islands' }, new Set())).toEqual([]);
  });

  it('takes which values give text from the form, and does not guess from a formula', () => {
    const medal = {
      name: 'Islands',
      scoring: { values: { medal: { text: 'gold' } } },
    };
    expect(givenValues(medal, null)).toBeNull();
    expect(givenValues(medal, new Set())).toEqual([{ name: 'medal', text: false }]);
    expect(givenValues(medal, new Set(['medal']))).toEqual([
      { name: 'medal', text: true },
    ]);
  });
});

describe('one leaderboard name', () => {
  it.each([
    ['Course Grade-book!', 'course_grade_book'],
    ['2026 results', 'leaderboard_2026_results'],
    ['', 'leaderboard'],
    ['é!@', 'leaderboard'],
    ['_Results', 'leaderboard__results'],
    ['a'.repeat(30), 'a'.repeat(24)],
  ])('makes the key for %s', (name, key) => expect(keyFromName(name, [])).toBe(key));
  it('avoids tasks, keys, and their written forms within the length limit', () => {
    expect(keyFromName('Course grade', ['course-grade', 'course_grade_2'])).toBe(
      'course_grade_3',
    );
    expect(keyFromName('a'.repeat(30), ['a'.repeat(24)])).toBe('a'.repeat(22) + '_2');
  });
  it('keeps a new name independent of a column in its own formula scope', () => {
    const fresh = blankLeaderboard([]);
    const named = withLeaderboardName(fresh, 'Points', []);
    expect(named.title).toBe('Points');
    expect(named.key).toBe('points_2');
  });
  it('keeps a saved key when its name changes', () => {
    const fresh = blankLeaderboard([]);
    expect(withLeaderboardName(fresh, 'Standings', []).key).toBe('standings');
    expect(withLeaderboardName({ ...fresh, saved: true }, 'Standings', []).key).toBe(
      fresh.key,
    );
  });
  it.each([
    ['organisers', 'all', 'Only organisers see this leaderboard, every row of it.'],
    [
      'contestants',
      'all',
      'Contestants see every row, ranked. Organisers always see every row.',
    ],
    [
      'contestants',
      'own',
      'Each contestant sees only their own row, with no place. Organisers always see every row, ranked.',
    ],
    [
      'contestants',
      'top',
      'Contestants see the top 10 rows, and their own row when it is lower. Organisers always see every row.',
    ],
    [
      'everyone',
      'all',
      'Everyone who can see the contest sees every row, ranked. Organisers always see every row.',
    ],
    [
      'everyone',
      'top',
      'Everyone who can see the contest sees the top 10 rows; a signed-in contestant also sees their own row when it is lower. Organisers always see every row.',
    ],
  ] as const)('explains %s / %s', (who, rows, line) =>
    expect(audienceSentence(who, rows, '10')).toBe(line),
  );
});
