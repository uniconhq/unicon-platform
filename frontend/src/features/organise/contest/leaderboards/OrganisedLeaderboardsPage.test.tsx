import { http, HttpResponse } from 'msw';
import { beforeEach, describe, expect, it } from 'vitest';
import { act, screen, waitFor, within } from '@testing-library/react';
import { specCatalogue } from '@/test/catalogue';
import { renderApp } from '@/test/render';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import {
  CONTEST_API,
  contestSettings,
  contestValues,
  repoFiles,
  settingsOf,
} from '@/test/organiser';
import type { CheckFormula, WriteSettings } from '@/api/schema';
import { answerFor, formulaChecks } from '@/test/formulas';
import { organisedContestant } from '@/test/contestant';
import userEvent from '@/test/user-event';
import { nth } from '@/test/nth';

const PAGE = '/orgs/acme/contests/spring/leaderboards';

/** The contest's settings with these leaderboards, as the form reads them. */
function withLeaderboards(leaderboards: unknown) {
  return http.get(`${CONTEST_API}/settings`, () =>
    HttpResponse.json(settingsOf({ ...contestValues, leaderboards })),
  );
}

/** Saves the server refuses with these problems; `sent` holds each one's body. */
function refusing(errors: { path: (string | number)[]; message: string }[]) {
  const sent: WriteSettings[] = [];
  const handler = http.put(`${CONTEST_API}/settings`, async ({ request }) => {
    sent.push((await request.json()) as WriteSettings);
    return problem(422, 'invalid_definition', { errors });
  });
  return Object.assign(handler, { sent });
}

const STANDINGS = [
  { key: 'standings', title: 'Standings', columns: [{ name: 'points', formula: 1 }] },
];

describe("a contest's leaderboards for its organisers", () => {
  beforeEach(() => {
    // The formula line measures its text. jsdom's ranges have no client rects.
    Range.prototype.getClientRects = () => {
      const rects = [] as unknown as DOMRectList;
      Object.defineProperty(rects, 'length', { value: 0 });
      rects.item = () => null;
      return rects;
    };
    server.use(
      signedIn,
      ...repoFiles,
      http.get('/api/v1/blocks', () => HttpResponse.json(specCatalogue())),
    );
  });

  it('shows observers formulas read-only without offering changes or tiles', async () => {
    server.use(...signedInAs('observer'), withLeaderboards(STANDINGS));
    renderApp(PAGE);
    const line = await screen.findByRole('textbox', { name: 'points' });
    expect(line).toHaveAttribute('contenteditable', 'false');
    expect(line).toHaveAttribute('aria-readonly', 'true');
    await userEvent.click(line);
    expect(screen.queryByText(/Click a tile to put it in/)).toBeNull();
    expect(screen.queryByRole('button', { name: 'Add a leaderboard' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Remove points' })).toBeNull();
  });

  it('adds a leaderboard and saves who sees it with the settings', async () => {
    const { handlers, sent } = contestSettings();
    server.use(...handlers);
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    const card = screen.getByRole('region', { name: 'Leaderboard leaderboard' });
    await userEvent.type(
      await within(card).findByRole('textbox', { name: 'points' }),
      '1',
    );
    await userEvent.click(within(card).getByRole('radio', { name: 'Contestants' }));
    await userEvent.click(
      within(card).getByRole('radio', { name: 'Only their own row' }),
    );
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]?.token).toBe('token-1');
    expect(sent[0]?.values).toEqual({
      ...contestValues,
      leaderboards: [
        {
          key: 'leaderboard',
          audience: { who: 'contestants', rows: 'own' },
          columns: [{ name: 'points', formula: 1 }],
          sort: [{ points: 'desc' }],
          display: ['points'],
        },
      ],
    });
  });

  it('starts a new leaderboard and a new column with no formula, for the organiser to say what counts', async () => {
    const { handlers, sent } = contestSettings();
    server.use(...handlers);
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Add a column' }));
    for (const name of ['points', 'column_2']) {
      const column = screen.getByRole('group', { name });
      expect(await within(column).findByText('empty')).toBeVisible();
    }
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    const [leaderboard] = sent[0]?.values['leaderboards'] as Record<string, unknown>[];
    expect(leaderboard?.['columns']).toEqual([
      { name: 'points' },
      { name: 'column_2' },
    ]);
  });

  describe('its preview', () => {
    const leaderboard = {
      key: 'standings',
      title: 'Standings',
      audience: { who: 'contestants' },
      columns: [{ name: 'points', formula: 1 }],
      sort: [{ points: 'desc' }],
      display: ['points'],
    };
    const ada = organisedContestant({ id: 'e-ada', display_name: 'ada' });

    async function seeAsAda() {
      await userEvent.selectOptions(
        await screen.findByRole('combobox', { name: 'See it as' }),
        'e-ada',
      );
    }

    beforeEach(() =>
      server.use(
        withLeaderboards([leaderboard]),
        http.get(`${CONTEST_API}/organise/contestants`, () => HttpResponse.json([ada])),
      ),
    );

    it('names its columns, and says it shows them as saved', async () => {
      server.use(
        http.get(`${CONTEST_API}/leaderboards/standings`, () =>
          HttpResponse.json({
            key: 'standings',
            title: 'Standings',
            headers: [
              {
                name: 'points',
                decimals: null,
                at_least: null,
                at_most: null,
                self_reported: [],
              },
            ],
            audience: { who: 'everyone', rows: 'all' },
            sort: [{ column: 'points', way: 'desc' }],
            dropped: [],
            frozen_from: null,
            as_organiser: true,
            rows: [
              {
                place: 1,
                contestant: { id: 'e-ada', name: 'ada' },
                frozen: 0,
                grading: 0,
                cells: [
                  {
                    column: 'points',
                    number: '42',
                    text: null,
                    outcome: null,
                    hidden: false,
                    counted: null,
                    waiting: null,
                  },
                ],
              },
            ],
          }),
        ),
      );
      renderApp(PAGE);
      await seeAsAda();

      const shown = await screen.findByRole('table', { name: 'Standings' });
      expect(within(shown).getByRole('columnheader', { name: 'points' })).toBeVisible();
      expect(within(shown).getByRole('row', { name: /ada/ })).toHaveTextContent('42');
      expect(
        screen.getByText(/The columns and the ranking are as last saved\./),
      ).toBeVisible();
    });

    it('says why it could not be read', async () => {
      server.use(
        http.get(`${CONTEST_API}/leaderboards/standings`, () => HttpResponse.error()),
      );
      renderApp(PAGE);
      await seeAsAda();

      expect(await screen.findByText('Cannot reach Unicon')).toBeVisible();
      expect(screen.queryByText('Save the leaderboard to preview it.')).toBeNull();
    });

    it('asks for a save first on a leaderboard not saved yet', async () => {
      renderApp(PAGE);
      await userEvent.click(
        await screen.findByRole('button', { name: 'Add a leaderboard' }),
      );
      const card = screen.getByRole('region', { name: 'Leaderboard leaderboard' });
      await userEvent.click(within(card).getByRole('radio', { name: 'Contestants' }));
      await userEvent.selectOptions(
        within(card).getByRole('combobox', { name: 'See it as' }),
        'e-ada',
      );

      expect(
        within(card).getByText('Save the leaderboard to preview it.'),
      ).toBeVisible();
    });
  });

  it('saves a new leaderboard though someone else moved a task’s due time meanwhile, and keeps that too', async () => {
    const { handlers, sent, elsewhere } = contestSettings();
    server.use(...handlers);
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    const tasks = [{ id: 'sort', due: '2026-10-15T09:00:00Z' }, { id: 'sum' }];
    elsewhere({ ...contestValues, tasks });
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    expect(
      await screen.findByText(/^Someone else changed other settings/),
    ).toBeVisible();
    expect(sent.at(-1)?.values).toEqual({
      ...contestValues,
      tasks,
      leaderboards: sent[0]?.values['leaderboards'],
    });
    expect(
      screen.getByRole('region', { name: 'Leaderboard leaderboard' }),
    ).toBeVisible();
  });

  it('asks before leaving with changes not saved, and leaves at once after the save', async () => {
    server.use(...contestSettings().handlers);
    const { router } = renderApp(PAGE);
    const away = '/orgs/acme/contests/spring';
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );

    await act(() => router.navigate(away));
    const asking = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    expect(asking).toHaveTextContent('Your changes to the leaderboards are not saved.');
    await userEvent.click(within(asking).getByRole('button', { name: 'Stay' }));
    expect(router.state.location.pathname).toBe(PAGE);

    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await screen.findByText('Saved.');
    await act(() => router.navigate(away));
    await waitFor(() => expect(router.state.location.pathname).toBe(away));
    expect(screen.queryByRole('dialog', { name: 'Leave without saving?' })).toBeNull();
  });

  it('offers the freeze only once there is a leaderboard', async () => {
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    expect(screen.getByRole('region', { name: 'Freeze' })).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: 'Remove leaderboard' }));
    expect(screen.queryByRole('region', { name: 'Freeze' })).toBeNull();
  });

  it("moves a column's sort and display once its name is done, not while it is typed", async () => {
    const { handlers, sent } = contestSettings();
    server.use(...handlers);
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    // A new column typed through `points` on its way leaves points' entries.
    await userEvent.click(screen.getByRole('button', { name: 'Add a column' }));
    const names = screen.getAllByRole('textbox', { name: 'Name' });
    const points = nth(names, 1);
    const added = nth(names, 2);
    await userEvent.clear(added);
    await userEvent.type(added, 'pointsx{Enter}');
    // Emptied on the way, the first column's entries follow its new name.
    await userEvent.clear(points);
    await userEvent.type(points, 'total{Enter}');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(sent).toHaveLength(1));
    const [leaderboard] = sent[0]?.values['leaderboards'] as Record<string, unknown>[];
    expect(leaderboard?.['columns']).toEqual([{ name: 'total' }, { name: 'pointsx' }]);
    expect(leaderboard?.['sort']).toEqual([{ total: 'desc' }]);
    expect(leaderboard?.['display']).toEqual(['total']);
  });

  it('marks the column a save refuses', async () => {
    server.use(
      refusing([
        {
          path: ['leaderboards', 'gradebook', 'columns', 'points'],
          message: 'This column is refused.',
        },
      ]),
    );
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    const key = nth(screen.getAllByRole('textbox', { name: 'Name' }), 0);
    await userEvent.clear(key);
    await userEvent.type(key, 'gradebook');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('This column is refused.')).toBeVisible();
  });

  it('names a refused leaderboard by the name its card shows, in the page’s words', async () => {
    server.use(
      refusing([
        { path: ['leaderboards', 'icpc', 'sort'], message: 'Rank by a column it has.' },
      ]),
    );
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    const name = nth(screen.getAllByRole('textbox', { name: 'Name' }), 0);
    await userEvent.clear(name);
    await userEvent.type(name, 'ICPC');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    const errors = await screen.findByRole('list', { name: 'Errors' });
    expect(
      within(errors).getByRole('link', { name: 'Leaderboards, ICPC: Ranking' }),
    ).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/leaderboards?field=icpc.sort',
    );
  });

  it('has one name and explains the top rows to contestants', async () => {
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    expect(screen.queryByRole('textbox', { name: 'Key' })).toBeNull();
    expect(screen.queryByRole('textbox', { name: 'Title' })).toBeNull();
    await userEvent.type(
      nth(screen.getAllByRole('textbox', { name: 'Name' }), 0),
      'Standings',
    );
    const card = screen.getByRole('region', { name: 'Leaderboard standings' });
    await userEvent.click(within(card).getByRole('radio', { name: 'Contestants' }));
    await userEvent.click(within(card).getByRole('radio', { name: 'The top rows' }));
    expect(
      within(card).getByText(
        'Contestants see the top 10 rows, and their own row when it is lower. Organisers always see every row.',
      ),
    ).toBeVisible();
  });

  it('shows each card’s key apart from its name, and heads each part', async () => {
    server.use(
      withLeaderboards([
        ...STANDINGS,
        { key: 'icpc', columns: [{ name: 'solved', formula: 1 }] },
      ]),
    );
    renderApp(PAGE);
    const standings = await screen.findByRole('region', {
      name: 'Leaderboard standings',
    });
    expect(
      within(standings).getByText('standings', { selector: 'code' }),
    ).toBeVisible();
    const icpc = screen.getByRole('region', { name: 'Leaderboard icpc' });
    expect(within(icpc).getByText('icpc', { selector: 'code' })).toBeVisible();
    for (const part of ['Columns', 'Ranking', 'Shown on the leaderboard']) {
      expect(
        within(standings).getByRole('heading', { level: 3, name: part }),
      ).toBeVisible();
    }
    const ranking = within(standings).getByRole('region', { name: 'Ranking' });
    expect(within(ranking).getByRole('button', { name: 'Rank by' })).toBeVisible();
  });

  it('says under the question that organisers see every row, while they alone see it', async () => {
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    const card = screen.getByRole('region', { name: 'Leaderboard leaderboard' });
    await userEvent.click(within(card).getByRole('radio', { name: 'Organisers only' }));
    const note = within(card).getByText(
      'Organisers always see every row, so this matters once contestants can see it.',
    );
    const first = within(card).getByRole('radio', { name: 'Every row' });
    expect(
      note.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).not.toBe(0);
  });

  it('keeps a saved leaderboard’s link when its name changes', async () => {
    server.use(withLeaderboards(STANDINGS));
    renderApp(PAGE);
    const card = await screen.findByRole('region', { name: 'Leaderboard standings' });
    const name = nth(within(card).getAllByRole('textbox', { name: 'Name' }), 0);
    await userEvent.clear(name);
    await userEvent.type(name, 'Final results');
    expect(within(card).getByText('standings', { selector: 'code' })).toBeVisible();
    expect(
      screen.queryByRole('region', { name: 'Leaderboard final_results' }),
    ).toBeNull();
  });

  it('puts a refused key under Name', async () => {
    server.use(
      refusing([
        { path: ['leaderboards', 'leaderboard'], message: 'That name is taken.' },
      ]),
    );
    renderApp(PAGE);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Add a leaderboard' }),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    expect(await screen.findByText('That name is taken.')).toBeVisible();
    expect(
      screen.getAllByRole('textbox', { name: 'Name' })[0],
    ).toHaveAccessibleDescription('That name is taken.');
  });

  it("shows the server's refusal of a column on that column", async () => {
    const main = [{ key: 'main', columns: [{ name: 'total', formula: 1 }] }];
    server.use(
      withLeaderboards(main),
      refusing([
        {
          path: ['leaderboards', 'main', 'columns', 'total'],
          message: 'Another column has this name.',
        },
      ]),
    );
    renderApp(PAGE);
    const card = await screen.findByRole('region', { name: 'Leaderboard main' });
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    const column = await within(card).findByRole('group', { name: 'total' });
    expect(within(column).getByText('Another column has this name.')).toBeVisible();
  });

  it('sends a column with no name for the server to refuse, and shows it on that column', async () => {
    const refused = refusing([
      {
        path: ['leaderboards', 'standings', 'columns', ''],
        message: 'Give the column a name.',
      },
    ]);
    server.use(withLeaderboards(STANDINGS), refused);
    renderApp(PAGE);
    const card = await screen.findByRole('region', { name: 'Leaderboard standings' });
    await userEvent.clear(
      nth(within(card).getAllByRole('textbox', { name: 'Name' }), 1),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    const column = within(card).getByRole('group', { name: 'the new column' });
    expect(await within(column).findByText('Give the column a name.')).toBeVisible();
    const [leaderboard] = refused.sent[0]?.values['leaderboards'] as Record<
      string,
      unknown
    >[];
    expect(leaderboard?.['columns']).toEqual([{ name: '', formula: 1 }]);
  });

  it('checks an edited column among the leaderboards, waits for it, and saves the tree of the server’s answer', async () => {
    const asked: CheckFormula[] = [];
    const tree = { block: 'add', of: [1, { column: 'nope' }] };
    server.use(
      formulaChecks(
        {
          '1 + nope': {
            tree,
            problems: [{ at: [4, 8], text: 'There is no column nope.' }],
          },
        },
        asked,
      ),
    );
    const refused = refusing([
      {
        path: ['leaderboards', 'standings', 'columns', 'points', 'of', 1],
        message: 'There is no column nope.',
      },
    ]);
    server.use(withLeaderboards(STANDINGS), refused);
    renderApp(PAGE);
    const line = await screen.findByRole('textbox', { name: 'points' });
    await userEvent.type(line, '{End} + nope');
    expect(await screen.findByText('Checking formulas…')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(refused.sent).toHaveLength(1));
    const [leaderboard] = refused.sent[0]?.values['leaderboards'] as Record<
      string,
      unknown
    >[];
    expect(leaderboard?.['columns']).toEqual([{ name: 'points', formula: tree }]);
    expect(asked.find((body) => body.text === '1 + nope')).toMatchObject({
      where: 'leaderboard',
      leaderboard: {
        leaderboard: 'standings',
        column: 'points',
        tasks: ['sort', 'sum'],
        // Its own column the server takes from the line.
        leaderboards: { standings: { points: null } },
      },
    });
  });

  it('takes the server’s tree for an edited column again once the columns around it change', async () => {
    const text = '1 + best';
    const named = { block: 'add', of: [1, { column: 'best' }] };
    const loose = { block: 'add', of: [1, { value: 'best' }] };
    server.use(
      http.post('/api/v1/formulas/check', async ({ request }) => {
        const body = (await request.json()) as CheckFormula;
        if (body.text !== text) return HttpResponse.json(answerFor(body));
        const known = 'best' in (body.leaderboard?.leaderboards?.['standings'] ?? {});
        return HttpResponse.json(
          answerFor(
            body,
            known
              ? { tree: named }
              : { tree: loose, problems: [{ at: [4, 8], text: 'There is no best.' }] },
          ),
        );
      }),
    );
    const refused = refusing([]);
    server.use(withLeaderboards(STANDINGS), refused);
    renderApp(PAGE);
    const line = await screen.findByRole('textbox', { name: 'points' });
    await userEvent.type(line, '{End} + best');
    await waitFor(() =>
      expect(line.querySelector('.cm-lintRange-error')).toHaveTextContent(/^best$/),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Add a column' }));
    const added = nth(screen.getAllByRole('textbox', { name: 'Name' }), -1);
    await userEvent.clear(added);
    await userEvent.type(added, 'best{Enter}');
    // Save waits for the check of the line at its new place.
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));

    await waitFor(() => expect(refused.sent).toHaveLength(1));
    const [leaderboard] = refused.sent[0]?.values['leaderboards'] as Record<
      string,
      unknown
    >[];
    expect(leaderboard?.['columns']).toEqual([
      { name: 'points', formula: named },
      { name: 'best' },
    ]);
  });

  it('holds the save back in the server’s words while an edited column does not read', async () => {
    server.use(
      formulaChecks({
        '1 +': { tree: null, problems: [{ at: [3, 3], text: 'Something goes here.' }] },
      }),
    );
    const refused = refusing([]);
    server.use(withLeaderboards(STANDINGS), refused);
    renderApp(PAGE);
    const line = await screen.findByRole('textbox', { name: 'points' });
    await userEvent.type(line, '{End} +');
    expect(
      await screen.findByText(
        'Fix before saving: The column “points” of “Standings” cannot be read: Something goes here.',
      ),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
    expect(refused.sent).toHaveLength(0);
  });

  it('shows a stored column by the server’s line for it', async () => {
    server.use(
      http.get(`${CONTEST_API}/settings`, () =>
        HttpResponse.json({
          ...settingsOf({ ...contestValues, leaderboards: STANDINGS }),
          formulas: { standings: { points: '(1)' } },
        }),
      ),
    );
    renderApp(PAGE);
    expect(await screen.findByRole('textbox', { name: 'points' })).toHaveTextContent(
      /^\(1\)$/,
    );
  });

  it('sends a freeze with no end for the server to refuse, and shows it under Until', async () => {
    const refused = refusing([
      { path: ['freeze', 'until'], message: 'Give the time the freeze ends.' },
    ]);
    server.use(withLeaderboards(STANDINGS), refused);
    renderApp(PAGE);
    const freeze = await screen.findByRole('region', { name: 'Freeze' });
    await userEvent.click(
      within(freeze).getByRole('checkbox', {
        name: 'Freeze the leaderboards near the end',
      }),
    );
    await userEvent.click(
      within(freeze).getByRole('button', { name: 'An hour before the end' }),
    );
    await userEvent.click(within(freeze).getByRole('radio', { name: 'A time' }));
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save' })).toBeEnabled(),
    );
    await userEvent.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(refused.sent).toHaveLength(1));
    expect(Object.keys(refused.sent[0]?.values['freeze'] as object)).toEqual(['from']);
    expect(
      await within(freeze).findByRole('radiogroup', { name: 'Until' }),
    ).toHaveAccessibleDescription('Give the time the freeze ends.');
  });

  it('says leaderboards it cannot read cannot be changed here', async () => {
    server.use(withLeaderboards({ standings: { columns: { points: 1 } } }));
    renderApp(PAGE);
    expect(
      await screen.findByText(
        'The leaderboards cannot be read, so they cannot be changed here.',
      ),
    ).toBeVisible();
    expect(screen.getByRole('link', { name: 'the stored settings' })).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/settings#file',
    );
    expect(screen.queryByRole('button', { name: 'Add a leaderboard' })).toBeNull();
  });

  it('says which task requests could not be read, so what is read of them is not checked', async () => {
    server.use(
      http.get(`${CONTEST_API}/tasks/sort/request`, () => problem(500, 'internal')),
    );
    renderApp(PAGE);

    expect(
      await screen.findByText(
        'The requests of sort could not be read, so what a leaderboard reads of it is not checked here.',
      ),
    ).toBeVisible();
  });

  it('says the blocks could not be loaded, which is why it cannot save', async () => {
    server.use(http.get('/api/v1/blocks', () => problem(500, 'internal')));
    renderApp(PAGE);

    expect(
      await screen.findByText(/The blocks formulas are made of could not be loaded/),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Save' })).toBeDisabled();
  });
});
