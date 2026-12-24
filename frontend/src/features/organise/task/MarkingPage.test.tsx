import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { http, HttpResponse } from 'msw';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import { renderApp } from '@/test/render';
import { afterAnswers, problem, server, signedIn } from '@/test/server';
import { passTime, withFakeTimers } from '@/test/timers';

const PAGE = '/orgs/acme/contests/spring/tasks/sum/marking';
const QUEUE = '/api/v1/orgs/:org/contests/:contest/tasks/:task/organise/queue';
const ENTER =
  '/api/v1/orgs/:org/contests/:contest/tasks/:task/organise/submissions/:number/entries';

const UNMARKED = { value: 'score', mark: null, at_least: '0', at_most: '10' };

const ADA = {
  closed_at: '2026-10-01T12:00:00Z',
  contestant: { id: 'ada', name: 'ada' },
  submissions: [
    {
      number: 4,
      counted_by: [{ leaderboard: 'gradebook', column: 'points' }],
      marks: [UNMARKED],
    },
  ],
};

describe('marking with nothing to mark', () => {
  withFakeTimers();

  it('shows the first submission to mark within half a minute', async () => {
    let queue: unknown[] = [];
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json(queue)),
    );
    renderApp(PAGE);
    expect(await screen.findByText('Nothing is waiting for a mark.')).toBeVisible();
    queue = [ADA];
    await passTime(30_000);
    expect(await screen.findByRole('heading', { name: 'ada' })).toBeVisible();
  });
});

describe('marking', () => {
  it('says a task not published yet has nothing to mark, not that it is not found', async () => {
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        problem(404, 'not_found', { detail: 'There is no such task.' }),
      ),
    );
    renderApp(PAGE);
    expect(
      await screen.findByText('Nothing to mark until the task is published.'),
    ).toBeVisible();
    expect(screen.queryByText('There is no such task.')).toBeNull();
  });

  it('has nothing waiting when counted submissions have no hand-marked values', async () => {
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          { ...ADA, submissions: [{ ...ADA.submissions[0], marks: [] }] },
        ]),
      ),
    );
    renderApp(PAGE);
    expect(await screen.findByText('Nothing is waiting for a mark.')).toBeVisible();
    expect(screen.queryByRole('heading', { name: 'ada' })).toBeNull();
  });

  it('saves a mark on Enter and says when', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.post(ENTER, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          value: 'score',
          mark: '7.5',
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7.5{Enter}');
    expect(body).toEqual({ value: 'score', mark: '7.5', seen: null });
    expect(await screen.findByText(/Saved /)).toBeVisible();
  });

  /** The queue, each mark posted held until `answers` lets the next one go, refused by `refuse`. */
  function slowMarks(refuse: (mark: string) => boolean = () => false) {
    const posted: string[] = [];
    const answers: (() => void)[] = [];
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.post(ENTER, async ({ request }) => {
        const { mark } = (await request.json()) as { mark: string };
        posted.push(mark);
        await new Promise<void>((go) => answers.push(go));
        return refuse(mark)
          ? problem(503, 'unavailable')
          : HttpResponse.json({
              value: 'score',
              mark,
              by: 7,
              at: '2026-10-25T01:00:00Z',
            });
      }),
    );
    return { posted, answers };
  }

  it('posts a mark once for Enter then Tab', async () => {
    const user = userEvent.setup();
    const { posted, answers } = slowMarks();
    renderApp(PAGE);
    await user.type(
      await screen.findByRole('textbox', { name: 'score' }),
      '8{Enter}{Tab}',
    );
    await waitFor(() => expect(answers).toHaveLength(1));
    answers[0]?.();
    expect(await screen.findByText(/Saved /)).toBeVisible();
    expect(posted).toEqual(['8']);
  });

  it('keeps what is typed while a mark is sent, and posts it after that one', async () => {
    const user = userEvent.setup();
    const { posted, answers } = slowMarks();
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7{Enter}');
    await waitFor(() => expect(answers).toHaveLength(1));
    await user.type(box, '.5{Tab}');
    expect(posted).toEqual(['7']);

    answers[0]?.();
    await waitFor(() => expect(answers).toHaveLength(2));
    expect(box).toHaveValue('7.5');
    answers[1]?.();
    expect(await screen.findByText(/Saved /)).toBeVisible();
    expect(box).toHaveValue('7.5');
    expect(posted).toEqual(['7', '7.5']);
  });

  it('posts a mark that did not go through again', async () => {
    const user = userEvent.setup();
    let down = true;
    const { posted, answers } = slowMarks(() => down);
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7{Enter}');
    await waitFor(() => expect(answers).toHaveLength(1));
    answers[0]?.();
    expect(await screen.findByText('unavailable detail')).toBeVisible();

    down = false;
    await user.type(box, '{Enter}');
    await waitFor(() => expect(posted).toEqual(['7', '7']));
    answers[1]?.();
    expect(await screen.findByText(/Saved /)).toBeVisible();
  });

  /**
   * The queue read while the mark was missing, and a server that keeps
   * `held`, refusing a mark sent by someone who was shown another.
   */
  function changedSince(held: string) {
    const kept = { mark: held as string | null, seen: [] as (string | null)[] };
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.post(ENTER, async ({ request }) => {
        const sent = (await request.json()) as { mark: string; seen: string | null };
        kept.seen.push(sent.seen);
        if (sent.seen !== kept.mark)
          return problem(409, 'mark_changed', {
            detail: `Someone set the mark for score to ${String(kept.mark)}.`,
            mark: kept.mark,
          });
        kept.mark = sent.mark;
        return HttpResponse.json({
          value: 'score',
          mark: sent.mark,
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    return kept;
  }

  it('says what someone else set the mark to, and saves over it only when entered again', async () => {
    const user = userEvent.setup();
    const kept = changedSince('8');
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7{Enter}');
    expect(
      await screen.findByText('Someone set the mark for score to 8.'),
    ).toBeVisible();
    expect(box).toHaveValue('7');

    // Leaving the box is not entering it again.
    await user.tab();
    expect(kept).toEqual({ mark: '8', seen: [null] });

    await user.type(box, '{Enter}');
    expect(await screen.findByText(/Saved by you/)).toBeVisible();
    expect(kept).toEqual({ mark: '7', seen: [null, '8'] });
  });

  it('refuses a mark typed while the one before was refused, not yet shown the change', async () => {
    const user = userEvent.setup();
    const kept = changedSince('8');
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7{Enter}.5{Tab}');
    expect(
      await screen.findByText('Someone set the mark for score to 8.'),
    ).toBeVisible();
    expect(box).toHaveValue('7.5');
    expect(kept).toEqual({ mark: '8', seen: [null, null] });
  });

  it('sends a second mark as one over the first', async () => {
    const user = userEvent.setup();
    const kept = changedSince('8');
    kept.mark = null;
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '7{Enter}.5{Tab}');
    expect(await screen.findByText(/Saved by you/)).toBeVisible();
    expect(kept).toEqual({ mark: '7.5', seen: [null, '7'] });
  });

  it('says the least and the most a mark may be', async () => {
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
    );
    renderApp(PAGE);
    expect(
      await screen.findByRole('textbox', { name: 'score' }),
    ).toHaveAccessibleDescription('From 0 to 10.');
  });

  it('says when a mark is outside its bounds', async () => {
    const user = userEvent.setup();
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.post(ENTER, () =>
        problem(422, 'invalid_mark', { detail: 'Give a number from 0 to 10.' }),
      ),
    );
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.type(box, '20{Enter}');
    expect(await screen.findByText('Give a number from 0 to 10.')).toBeVisible();
  });

  it('drops a saved mark from unmarked only', async () => {
    const user = userEvent.setup();
    let mark: string | null = null;
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          {
            ...ADA,
            submissions: [{ ...ADA.submissions[0], marks: [{ ...UNMARKED, mark }] }],
          },
        ]),
      ),
      http.post(ENTER, async ({ request }) => {
        const body = (await request.json()) as { mark: string };
        mark = body.mark;
        return HttpResponse.json({
          value: 'score',
          mark: body.mark,
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    renderApp(PAGE);
    await user.click(await screen.findByRole('checkbox', { name: 'Unmarked only' }));
    await user.type(screen.getByRole('textbox', { name: 'score' }), '7.5{Enter}');
    expect(await screen.findByText('Nothing is waiting for a mark.')).toBeVisible();
  });

  it('keeps showing a mark that was refused, whatever the page is told to show', async () => {
    const user = userEvent.setup();
    const marked = (number: number, leaderboard: string, mark: string | null) => ({
      number,
      counted_by: [{ leaderboard, column: 'points' }],
      marks: [{ ...UNMARKED, mark }],
    });
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          {
            ...ADA,
            submissions: [marked(4, 'gradebook', '6'), marked(5, 'icpc', null)],
          },
        ]),
      ),
      http.post(ENTER, () =>
        problem(422, 'invalid_mark', { detail: 'Give a number from 0 to 10.' }),
      ),
    );
    renderApp(PAGE);
    const [box] = await screen.findAllByRole('textbox', { name: 'score' });
    if (box === undefined) throw new Error('there is a box for each submission');
    await user.type(box, '5{Enter}');
    expect(await screen.findByText('Give a number from 0 to 10.')).toBeVisible();

    await user.click(screen.getByRole('checkbox', { name: 'Unmarked only' }));
    await user.selectOptions(
      screen.getByRole('combobox', { name: 'Leaderboard' }),
      'icpc',
    );
    expect(box).toBeVisible();
    expect(box).toHaveValue('65');
    expect(screen.getByText('Give a number from 0 to 10.')).toBeVisible();

    await user.type(box, '{Backspace}');
    await waitFor(() => expect(box).not.toBeInTheDocument());
    expect(screen.getAllByRole('textbox', { name: 'score' })).toHaveLength(1);
  });

  it('clears a mark by leaving the box empty', async () => {
    const user = userEvent.setup();
    let body: unknown = null;
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          {
            ...ADA,
            submissions: [
              { ...ADA.submissions[0], marks: [{ ...UNMARKED, mark: '7.5' }] },
            ],
          },
        ]),
      ),
      http.post(ENTER, async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({
          value: 'score',
          mark: '',
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.clear(box);
    await user.type(box, '{Enter}');
    expect(body).toEqual({ value: 'score', mark: '', seen: '7.5' });
  });

  it('posts nothing when the box did not change, and refuses a mark that is no decimal', async () => {
    const user = userEvent.setup();
    let posts = 0;
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          {
            ...ADA,
            submissions: [
              { ...ADA.submissions[0], marks: [{ ...UNMARKED, mark: '7.5' }] },
            ],
          },
        ]),
      ),
      http.post(ENTER, () => {
        posts += 1;
        return HttpResponse.json({
          value: 'score',
          mark: '7.5',
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    await user.click(box);
    await user.tab();
    await user.type(box, '{Enter}');
    expect(posts).toBe(0);
    await user.clear(box);
    await user.type(box, 'seven{Enter}');
    expect(
      await screen.findByText('Write the mark as a plain decimal, such as 7.5.'),
    ).toBeVisible();
    expect(posts).toBe(0);
  });
});

describe('leaving the marking page', () => {
  const LOST = 'Some marks you typed';

  /** The queue with nothing marked, and what the server says to each mark posted. */
  function answering(answer: (mark: string) => Response) {
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.post(ENTER, async ({ request }) =>
        answer(((await request.json()) as { mark: string }).mark),
      ),
    );
  }
  const taken = (mark: string) =>
    HttpResponse.json({ value: 'score', mark, by: 7, at: '2026-10-25T01:00:00Z' });

  it('by a link asks first when the mark typed is refused, and says why on staying', async () => {
    const user = userEvent.setup();
    answering(() =>
      problem(422, 'invalid_mark', { detail: 'Give a number from 0 to 10.' }),
    );
    const { router } = renderApp(PAGE);
    await user.type(await screen.findByRole('textbox', { name: 'score' }), '75{Tab}');
    await expectAskedToLeave(router, LOST);
    expect(await screen.findByText('Give a number from 0 to 10.')).toBeVisible();
    expect(screen.getByRole('textbox', { name: 'score' })).toHaveValue('75');
  });

  it('by a link goes there once the mark typed is saved', async () => {
    const user = userEvent.setup();
    answering(taken);
    const { router } = renderApp(PAGE);
    await user.type(await screen.findByRole('textbox', { name: 'score' }), '7');
    await user.click(screen.getByRole('link', { name: 'Unicon, home' }));
    await waitFor(() => expect(router.state.location.pathname).toBe('/'));
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
  });

  it('by closing the tab asks first while a mark is typed, not once it is saved', async () => {
    const user = userEvent.setup();
    answering(taken);
    const { router } = renderApp(PAGE);
    const closes = () =>
      window.dispatchEvent(new Event('beforeunload', { cancelable: true }));
    await user.type(await screen.findByRole('textbox', { name: 'score' }), '7');
    expect(closes()).toBe(false);
    await user.keyboard('{Enter}');
    expect(await screen.findByText(/Saved by you/)).toBeVisible();
    expect(closes()).toBe(true);
    await expectLeavesAtOnce(router);
  });
});

describe('a mark someone else sets', () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  /** Kenny's own mark, then another by someone else, of which the page is told. */
  async function markedAgain(meanwhile: (box: HTMLElement) => Promise<void>) {
    const user = userEvent.setup();
    let mark: string | null = null;
    const seen: (string | null)[] = [];
    server.use(
      signedIn,
      http.get(QUEUE, () =>
        HttpResponse.json([
          {
            ...ADA,
            submissions: [{ ...ADA.submissions[0], marks: [{ ...UNMARKED, mark }] }],
          },
        ]),
      ),
      http.post(ENTER, async ({ request }) => {
        const sent = (await request.json()) as { mark: string; seen: string | null };
        seen.push(sent.seen);
        mark = sent.mark;
        return HttpResponse.json({
          value: 'score',
          mark,
          by: 7,
          at: '2026-10-25T01:00:00Z',
        });
      }),
    );
    renderApp(PAGE);
    const box = await screen.findByRole('textbox', { name: 'score' });
    openStream();
    await user.type(box, '7{Enter}');
    expect(await screen.findByText(/Saved by you/)).toBeVisible();
    await meanwhile(box);
    mark = '9';
    await afterAnswers(comeBackToTab);
    return { user, box, seen };
  }

  it('is shown, and is the one a new mark goes over', async () => {
    const { user, box, seen } = await markedAgain(() => Promise.resolve());
    await waitFor(() => expect(box).toHaveValue('9'));
    expect(screen.queryByText(/Saved by you/)).toBeNull();
    await user.type(box, '.5{Enter}');
    await waitFor(() => expect(seen).toEqual([null, '9']));
  });

  it('does not take the place of one being typed', async () => {
    const { user, box, seen } = await markedAgain((typing) =>
      userEvent.type(typing, '.5'),
    );
    expect(box).toHaveValue('7.5');
    await user.type(box, '{Enter}');
    await waitFor(() => expect(seen).toEqual([null, '7']));
  });
});

describe('a submission to mark, opened', () => {
  it('lists each input and each part under it, each file at the address the backend gives', async () => {
    const user = userEvent.setup();
    const at = '/-/downloads/acme/spring/sum/contestants/ada/4';
    server.use(
      signedIn,
      http.get(QUEUE, () => HttpResponse.json([ADA])),
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/organise/submissions/:number',
        () => HttpResponse.json({ number: 4, grading: null }),
      ),
      http.get(
        '/api/v1/orgs/:org/contests/:contest/tasks/:task/organise/submissions/:number/files',
        () =>
          HttpResponse.json({
            number: 4,
            inputs: {
              code: {
                files: [
                  { path: 'files/code/main.py', href: `${at}/files/code/main.py` },
                ],
                value: null,
                parts: null,
              },
              out: {
                files: [],
                value: null,
                parts: {
                  '1': {
                    files: [
                      {
                        path: 'files/out/1/a b.txt',
                        href: `${at}/files/out/1/a%20b.txt`,
                      },
                    ],
                    value: null,
                  },
                  '2': { files: [], value: '7' },
                },
              },
            },
          }),
      ),
      http.get('/api/v1/orgs/:org/contests/:contest/tasks/:task/page', () =>
        HttpResponse.json({
          inputs: [
            { id: 'code', label: 'Solution', parts: null },
            {
              id: 'out',
              label: 'Outputs',
              parts: [
                { title: 'Small', max_size: 1024 },
                { title: null, max_size: 1024 },
              ],
            },
          ],
        }),
      ),
    );
    renderApp(PAGE);
    await user.click(
      await screen.findByRole('button', { name: 'Open the submission' }),
    );
    const files = await screen.findByRole('list', { name: 'Files' });
    const links = await within(files).findAllByRole('link');
    expect(links.map((link) => [link.textContent, link.getAttribute('href')])).toEqual([
      ['main.py', `${at}/files/code/main.py`],
      ['1/a b.txt', `${at}/files/out/1/a%20b.txt`],
    ]);
    await waitFor(() => {
      expect(
        within(files)
          .getAllByRole('listitem')
          .map((item) => item.textContent),
      ).toEqual(['Solution: main.py', 'Outputs, Small: 1/a b.txt']);
    });
    expect(screen.getByRole('list', { name: 'Values given' })).toHaveTextContent(
      'Outputs, Part 2: 7',
    );
  });
});
