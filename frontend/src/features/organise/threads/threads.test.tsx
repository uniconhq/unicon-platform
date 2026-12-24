import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { expectNoWordsWhileSent } from '@/test/sending';
import type { Announcement, Question } from '@/api/schema';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';
import {
  afterAnswers,
  announcement,
  problem,
  question,
  server,
  signedIn,
} from '@/test/server';
import { organisedContestant } from '@/test/contestant';
import { taskRequestOf } from '@/test/organiser';
import { nth } from '@/test/nth';

const CONTEST_API = '/api/v1/orgs/:org/contests/:contest';

describe("a contest's announcements, for its organisers", () => {
  it('posts, edits and closes, keeping a closed one readable and offering no delete', async () => {
    let listed: Announcement[] = [announcement()];
    const sent: unknown[] = [];
    const closing =
      (closed: boolean) =>
      ({ params }: { params: Record<string, unknown> }) => {
        listed = listed.map((found) =>
          String(found.number) === params['number'] ? { ...found, closed } : found,
        );
        return HttpResponse.json(
          listed.find((found) => String(found.number) === params['number']),
        );
      };
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, () => HttpResponse.json(listed)),
      http.post(`${CONTEST_API}/announcements`, async ({ request }) => {
        const body = (await request.json()) as { title: string; body: string };
        sent.push(body);
        const made = announcement({ number: 2, ...body });
        listed = [...listed, made];
        return HttpResponse.json(made, { status: 201 });
      }),
      http.post(`${CONTEST_API}/announcements/:number/close`, closing(true)),
      http.post(`${CONTEST_API}/announcements/:number/reopen`, closing(false)),
    );
    renderApp('/orgs/acme/contests/spring/announcements');

    const form = await screen.findByRole('form', { name: 'Post announcement' });
    await userEvent.type(within(form).getByLabelText(/Title/), 'Lunch');
    await userEvent.type(within(form).getByLabelText(/Text/), 'At noon.');
    await userEvent.click(
      within(form).getByRole('button', { name: 'Post announcement' }),
    );
    await waitFor(() =>
      expect(sent).toEqual([
        {
          title: 'Lunch',
          body: 'At noon.',
          idempotency_key: expect.stringMatching(/^[A-Za-z0-9_-]{8,128}$/) as string,
        },
      ]),
    );
    expect(await screen.findByText('Lunch')).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Close Welcome' }));
    const asked = await screen.findByRole('dialog', {
      name: 'Close this announcement?',
    });
    expect(asked).toHaveTextContent(
      'Contestants will no longer see “Welcome” on the contest’s page.',
    );
    expect(asked).toHaveTextContent('you can reopen it');
    const list = nth(screen.getAllByRole('list', { name: 'Announcements' }), 0);
    expect(within(list).queryByText(/· closed/)).toBeNull();
    await userEvent.click(within(asked).getByRole('button', { name: 'Close it' }));

    await waitFor(() => expect(within(list).getByText(/· closed/)).toBeVisible());
    expect(within(list).getByText('Welcome')).toBeVisible();
    expect(screen.queryByRole('button', { name: /Delete/ })).toBeNull();

    await userEvent.click(within(list).getByRole('button', { name: 'Reopen Welcome' }));
    await waitFor(() => expect(within(list).queryByText(/· closed/)).toBeNull());
    expect(within(list).getByRole('button', { name: 'Close Welcome' })).toBeVisible();
  });

  it('asks before leaving with an announcement not posted, and leaves at once after posting it', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, () => HttpResponse.json([])),
      http.post(`${CONTEST_API}/announcements`, () =>
        HttpResponse.json(announcement(), { status: 201 }),
      ),
    );
    const { router } = renderApp('/orgs/acme/contests/spring/announcements');
    const form = within(await screen.findByRole('form', { name: 'Post announcement' }));
    const title = form.getByLabelText(/Title/);
    await userEvent.type(title, 'Lunch');
    await userEvent.type(form.getByLabelText(/Text/), 'At noon.');

    await expectAskedToLeave(router, 'Your changes to the announcement');

    await userEvent.click(form.getByRole('button', { name: 'Post announcement' }));
    await waitFor(() => expect(title).toHaveValue(''));
    await expectLeavesAtOnce(router);
  });

  it('says closing a public answer takes it from the contestant who asked', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, () =>
        HttpResponse.json([
          announcement({
            answers_question: true,
            answers: { asker: 'contestant0e000000000040008000000000000020', number: 3 },
          }),
        ]),
      ),
      http.get(`${CONTEST_API}/organise/contestants`, () =>
        HttpResponse.json([organisedContestant({ display_name: 'Red' })]),
      ),
    );
    renderApp('/orgs/acme/contests/spring/announcements');

    await userEvent.click(await screen.findByRole('button', { name: 'Close Welcome' }));
    const asked = await screen.findByRole('dialog', {
      name: 'Close this announcement?',
    });
    await waitFor(() =>
      expect(asked).toHaveTextContent(
        'It answers a question from Red, whose question will then say the answer was closed.',
      ),
    );
  });

  it('reopens a task’s closed announcement at the task, saying closing hides it there', async () => {
    let listed: Announcement[] = [
      announcement({
        closed: true,
        where: { org: 'acme', contest: 'spring', task: 'sum' },
      }),
    ];
    const reopened: string[] = [];
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/tasks/:task/announcements`, () =>
        HttpResponse.json(listed),
      ),
      http.post(
        `${CONTEST_API}/tasks/:task/announcements/:number/reopen`,
        ({ params }) => {
          reopened.push(`${String(params['task'])}/${String(params['number'])}`);
          listed = listed.map((found) => ({ ...found, closed: false }));
          return HttpResponse.json(listed[0]);
        },
      ),
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum/announcements');

    await userEvent.click(
      await screen.findByRole('button', { name: 'Reopen Welcome' }),
    );
    await waitFor(() => expect(reopened).toEqual(['sum/1']));
    await userEvent.click(await screen.findByRole('button', { name: 'Close Welcome' }));
    expect(
      await screen.findByRole('dialog', { name: 'Close this announcement?' }),
    ).toHaveTextContent('on the task’s page or the contest’s');
  });
});

describe('posting an announcement', () => {
  it('sends once however often Post is clicked while the list catches up', async () => {
    let posted = 0;
    let release: () => void = () => undefined;
    const slowList = new Promise<void>((resolve) => {
      release = resolve;
    });
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, async () => {
        if (posted > 0) await slowList;
        return HttpResponse.json([]);
      }),
      http.post(`${CONTEST_API}/announcements`, () => {
        posted += 1;
        return HttpResponse.json(announcement({ number: 2 }), { status: 201 });
      }),
    );
    renderApp('/orgs/acme/contests/spring/announcements');

    const form = await screen.findByRole('form', { name: 'Post announcement' });
    await userEvent.type(within(form).getByLabelText(/Title/), 'Lunch');
    await userEvent.type(within(form).getByLabelText(/Text/), 'At noon.');
    const post = within(form).getByRole('button', { name: 'Post announcement' });
    await userEvent.click(post);
    await waitFor(() => expect(posted).toBe(1));
    await userEvent.click(post);
    release();

    await waitFor(() => expect(within(form).getByLabelText(/Title/)).toHaveValue(''));
    expect(posted).toBe(1);
  });

  it('sends it again with its key after a lost answer, and the next one with another', async () => {
    const keys: string[] = [];
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, () => HttpResponse.json([])),
      http.post(`${CONTEST_API}/announcements`, async ({ request }) => {
        keys.push(
          ((await request.json()) as { idempotency_key: string }).idempotency_key,
        );
        return keys.length === 1
          ? HttpResponse.error()
          : HttpResponse.json(announcement(), { status: 201 });
      }),
    );
    renderApp('/orgs/acme/contests/spring/announcements');
    const form = within(await screen.findByRole('form', { name: 'Post announcement' }));
    const title = form.getByLabelText(/Title/);
    const post = form.getByRole('button', { name: 'Post announcement' });
    const write = async () => {
      await userEvent.type(title, 'Lunch');
      await userEvent.type(form.getByLabelText(/Text/), 'At noon.');
      await userEvent.click(post);
    };
    await write();
    expect(await form.findByText('Cannot reach Unicon')).toBeVisible();
    await userEvent.click(post);
    await waitFor(() => expect(title).toHaveValue(''));
    await write();
    await waitFor(() => expect(keys).toHaveLength(3));
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[1]);
  });
});

describe('an announcement someone else changes during an edit', () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  /** `at` a contest or a task, whose server refuses an edit of what it no longer says. */
  async function editing(at: 'contest' | 'task') {
    const place = at === 'contest' ? CONTEST_API : `${CONTEST_API}/tasks/:task`;
    const held = { title: 'Welcome', body: 'Good luck.' };
    const seen: unknown[] = [];
    server.use(
      signedIn,
      http.get(`${place}/announcements`, () =>
        HttpResponse.json([announcement({ ...held })]),
      ),
      http.patch(`${place}/announcements/:number`, async ({ request }) => {
        const { seen: read, ...text } = (await request.json()) as typeof held & {
          seen: typeof held;
        };
        seen.push(read);
        if (read.title !== held.title || read.body !== held.body)
          return problem(409, 'announcement_changed', {
            detail: 'Someone changed this announcement after you opened it.',
            now: { ...held },
          });
        Object.assign(held, text);
        return HttpResponse.json(announcement({ ...held }));
      }),
    );
    renderApp(
      `/orgs/acme/contests/spring${at === 'contest' ? '' : '/tasks/sum'}/announcements`,
    );
    await userEvent.click(await screen.findByRole('button', { name: 'Edit Welcome' }));
    openStream();
    const form = screen.getByRole('form', { name: 'Save Welcome' });
    await userEvent.type(within(form).getByLabelText(/^Text/), ' Have fun.');
    held.body = 'The room moved to B2.';
    // The page reads theirs during the edit, which still began from what was shown.
    await afterAnswers(comeBackToTab);
    await userEvent.click(within(form).getByRole('button', { name: 'Save Welcome' }));
    const changed = await within(form).findByRole('alert');
    expect(changed).toHaveTextContent(
      'Someone changed this announcement after you opened it.',
    );
    expect(within(changed).getByLabelText('Text now')).toHaveValue(
      'The room moved to B2.',
    );
    expect(within(form).getByLabelText(/^Text(?! now)/)).toHaveValue(
      'Good luck. Have fun.',
    );
    expect(held.body).toBe('The room moved to B2.');
    return { form, held, seen };
  }

  it.each(['contest', 'task'] as const)(
    'is written over only once the organiser has seen it, at a %s',
    async (at) => {
      const { form, held, seen } = await editing(at);
      await userEvent.click(
        within(form).getByRole('button', { name: 'Save yours over theirs' }),
      );
      await waitFor(() => expect(form).not.toBeInTheDocument());
      expect(held.body).toBe('Good luck. Have fun.');
      expect(seen).toEqual([
        { title: 'Welcome', body: 'Good luck.' },
        { title: 'Welcome', body: 'The room moved to B2.' },
      ]);
    },
  );

  it('stays as theirs when the organiser lets the edit go', async () => {
    const { form, held, seen } = await editing('contest');
    await userEvent.click(within(form).getByRole('button', { name: 'Cancel' }));
    expect(await screen.findByText('The room moved to B2.')).toBeVisible();
    expect(held.body).toBe('The room moved to B2.');
    expect(seen).toHaveLength(1);
  });
});

const QUESTION_API = `${CONTEST_API}/organise/questions/:asker/:number`;
const INBOX_API = '/api/v1/orgs/:org/questions';

/**
 * A list of questions at `list`, the inbox listing the open ones alone, and
 * the routes that change one, keeping what each change did, in order.
 */
function questionRoutes(start: Question[], list: string) {
  let listed = start;
  const did: string[] = [];
  const update = (number: unknown, change: Partial<Question>) => {
    listed = listed.map((found) =>
      String(found.number) === number ? { ...found, ...change } : found,
    );
    return HttpResponse.json(listed.find((found) => String(found.number) === number));
  };
  server.use(
    signedIn,
    http.get(list, () =>
      HttpResponse.json(
        list === INBOX_API ? listed.filter((found) => !found.answered) : listed,
      ),
    ),
    http.post(`${QUESTION_API}/replies`, async ({ params, request }) => {
      const { body, mark } = (await request.json()) as { body: string; mark: boolean };
      did.push(`reply ${String(params.number)} mark ${String(mark)}`);
      const found = listed.find((each) => String(each.number) === params.number);
      return update(params.number, {
        ...(mark && { answered: true, closed: true }),
        messages: [
          ...(found?.messages ?? []),
          { from_asker: false, body, at: '2026-09-12T09:30:00Z', announcement: null },
        ],
      });
    }),
    http.post(`${QUESTION_API}/announcement`, async ({ params, request }) => {
      const sent = (await request.json()) as { title: string; mark: boolean };
      did.push(
        `announce ${String(params.number)} ${sent.title} mark ${String(sent.mark)}`,
      );
      const found = listed.find((each) => String(each.number) === params.number);
      const question = {
        ...found,
        answered: sent.mark || found?.answered === true,
        messages: [
          ...(found?.messages ?? []),
          {
            from_asker: false,
            body: `Answered publicly in the announcement ‘${sent.title}’`,
            at: '2026-09-12T09:30:00Z',
            announcement: { task: null, number: 4, title: sent.title },
          },
        ],
      };
      listed = listed.map((each) =>
        String(each.number) === params.number ? (question as Question) : each,
      );
      return HttpResponse.json({ announcement: {}, question }, { status: 201 });
    }),
    http.put(`${QUESTION_API}/answered`, ({ params }) => {
      did.push(`mark ${String(params.number)}`);
      return update(params.number, { answered: true, closed: true });
    }),
    http.delete(`${QUESTION_API}/answered`, ({ params }) => {
      did.push(`reopen ${String(params.number)}`);
      return update(params.number, { answered: false, closed: false });
    }),
  );
  return did;
}

describe('the inbox', () => {
  it('lists the open questions, and asks before marking one answered with no reply', async () => {
    const did = questionRoutes([question()], INBOX_API);
    renderApp('/orgs/acme/questions');

    expect(await screen.findByText('Input size?')).toBeVisible();
    expect(screen.getByText(/Replying marks a question answered/)).toBeVisible();
    await userEvent.click(
      screen.getByRole('button', { name: 'Mark Input size? answered' }),
    );
    const asked = await screen.findByRole('dialog', {
      name: 'Mark it answered without a reply?',
    });
    expect(asked).toHaveTextContent(
      'The contestant sees it answered with no answer from you',
    );
    expect(did).toEqual([]);
    await userEvent.click(
      within(asked).getByRole('button', { name: 'Mark it answered' }),
    );

    expect(
      await screen.findByText('No questions are waiting for an answer.'),
    ).toBeVisible();
    expect(did).toEqual(['mark 1']);
  });

  it('asks before leaving with a reply not sent, whichever of the questions it is to', async () => {
    questionRoutes(
      [question(), question({ number: 2, title: 'Output format?' })],
      INBOX_API,
    );
    const { router } = renderApp('/orgs/acme/questions');
    const reply = async (to: string) => {
      await userEvent.click(
        await screen.findByRole('button', { name: `Reply to ${to}` }),
      );
      return within(screen.getByRole('form', { name: `Reply to ${to}` }));
    };
    const first = await reply('Input size?');
    await userEvent.type(first.getByRole('textbox', { name: 'Answer' }), 'Up to 10.');
    // Opened after, with nothing typed.
    const second = await reply('Output format?');

    await expectAskedToLeave(router, 'The words of your reply');

    await userEvent.click(first.getByRole('button', { name: 'Send reply' }));
    await waitFor(() =>
      expect(screen.queryByRole('form', { name: 'Reply to Input size?' })).toBeNull(),
    );
    expect(second.getByRole('textbox', { name: 'Answer' })).toBeVisible();
    await expectLeavesAtOnce(router);
  });

  it('marks a question answered as the reply goes, unless told not to', async () => {
    const did = questionRoutes(
      [question(), question({ number: 2, title: 'Output format?' })],
      INBOX_API,
    );
    renderApp('/orgs/acme/questions');

    // The reply form is folded until Reply opens it, in place.
    expect(screen.queryByRole('form', { name: 'Reply to Input size?' })).toBeNull();
    await userEvent.click(
      await screen.findByRole('button', { name: 'Reply to Input size?' }),
    );
    const first = await screen.findByRole('form', { name: 'Reply to Input size?' });
    expect(
      within(first).getByRole('checkbox', { name: /Mark it answered/ }),
    ).toBeChecked();
    await userEvent.type(
      within(first).getByRole('textbox', { name: 'Answer' }),
      'Up to 10^5.',
    );
    await userEvent.click(within(first).getByRole('button', { name: 'Send reply' }));
    await waitFor(() => expect(did).toEqual(['reply 1 mark true']));

    await userEvent.click(
      screen.getByRole('button', { name: 'Reply to Output format?' }),
    );
    const second = screen.getByRole('form', { name: 'Reply to Output format?' });
    await userEvent.click(
      within(second).getByRole('checkbox', { name: /Mark it answered/ }),
    );
    await userEvent.type(
      within(second).getByRole('textbox', { name: 'Answer' }),
      'Looking into it.',
    );
    await userEvent.click(within(second).getByRole('button', { name: 'Send reply' }));
    await waitFor(() =>
      expect(did).toEqual(['reply 1 mark true', 'reply 2 mark false']),
    );
    expect(await screen.findByText('Looking into it.')).toBeVisible();
    expect(screen.queryByRole('form', { name: 'Reply to Output format?' })).toBeNull();

    // Replied to already, so marking it asks nothing.
    await userEvent.click(
      screen.getByRole('button', { name: 'Mark Output format? answered' }),
    );
    await waitFor(() =>
      expect(did).toEqual(['reply 1 mark true', 'reply 2 mark false', 'mark 2']),
    );
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});

describe('what is being sent', () => {
  it('takes no more words of a reply, nor another choice of who reads it', async () => {
    questionRoutes([question()], INBOX_API);
    server.use(http.post(`${QUESTION_API}/announcement`, () => delay('infinite')));
    renderApp('/orgs/acme/questions');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Reply to Input size?' }),
    );
    const form = within(screen.getByRole('form', { name: 'Reply to Input size?' }));
    const answer = form.getByRole('textbox', { name: 'Answer' });
    await userEvent.type(answer, 'Up to 10.');
    await userEvent.click(form.getByRole('radio', { name: /^Every contestant/ }));
    await expectNoWordsWhileSent(
      answer,
      form.getByRole('button', { name: 'Post the announcement' }),
    );
    const title = form.getByRole('textbox', { name: 'Announcement title' });
    await userEvent.type(title, '!');
    expect(title).toHaveValue('Input size?');
    expect(form.getByRole('radio', { name: /^Only the asker/ })).toBeDisabled();
    expect(form.getByRole('checkbox', { name: /Mark it answered/ })).toBeDisabled();
  });

  it('takes no more words of an announcement, posted or edited', async () => {
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/announcements`, () =>
        HttpResponse.json([announcement()]),
      ),
      http.post(`${CONTEST_API}/announcements`, () => delay('infinite')),
      http.patch(`${CONTEST_API}/announcements/:number`, () => delay('infinite')),
    );
    renderApp('/orgs/acme/contests/spring/announcements');
    const post = within(await screen.findByRole('form', { name: 'Post announcement' }));
    const title = post.getByLabelText(/Title/);
    await userEvent.type(title, 'Lunch');
    await userEvent.type(post.getByLabelText(/Text/), 'At noon.');
    await expectNoWordsWhileSent(
      post.getByLabelText(/Text/),
      post.getByRole('button', { name: 'Post announcement' }),
    );
    await userEvent.type(title, '!');
    expect(title).toHaveValue('Lunch');

    await userEvent.click(await screen.findByRole('button', { name: 'Edit Welcome' }));
    const edit = within(screen.getByRole('form', { name: 'Save Welcome' }));
    await expectNoWordsWhileSent(
      edit.getByLabelText(/Text/),
      edit.getByRole('button', { name: 'Save Welcome' }),
    );
  });
});

describe('a reply whose answer was lost', () => {
  it('is sent again with its key, so it is posted once', async () => {
    const keys: string[] = [];
    questionRoutes([question()], INBOX_API);
    server.use(
      http.post(`${QUESTION_API}/replies`, async ({ request }) => {
        const sent = (await request.clone().json()) as { idempotency_key: string };
        keys.push(sent.idempotency_key);
        return keys.length === 1 ? HttpResponse.error() : undefined;
      }),
    );
    renderApp('/orgs/acme/questions');
    await userEvent.click(
      await screen.findByRole('button', { name: 'Reply to Input size?' }),
    );
    await userEvent.type(screen.getByRole('textbox', { name: 'Answer' }), 'Up to 10.');
    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }));
    expect(await screen.findByText('Cannot reach Unicon')).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Send reply' }));
    expect(
      await screen.findByText('No questions are waiting for an answer.'),
    ).toBeVisible();
    expect(keys[0]).toMatch(/^[A-Za-z0-9_-]{8,128}$/);
    expect(keys[1]).toBe(keys[0]);
  });
});

describe('a reply being typed when a colleague answers first', () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  const late = question({ title: 'Is the input sorted?' });
  const answered = {
    ...late,
    answered: true,
    messages: [
      {
        body: 'Yes.',
        at: '2026-09-12T09:30:00Z',
        from_asker: false,
        announcement: null,
      },
    ],
  };

  it('stays on the contest’s page, under the answer, until it is closed', async () => {
    let asked = [late];
    server.use(
      signedIn,
      http.get(`${CONTEST_API}/organise/questions`, () => HttpResponse.json(asked)),
    );
    renderApp('/orgs/acme/contests/spring/questions');
    await userEvent.click(await screen.findByRole('button', { name: /^Reply to/ }));
    await userEvent.type(screen.getByLabelText(/^Answer/), 'It is, and');
    openStream();

    asked = [answered];
    await afterAnswers(comeBackToTab);

    expect(screen.getByLabelText(/^Answer/)).toHaveValue('It is, and');
    expect(screen.getByText('Yes.')).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.queryByRole('article', { name: late.title })).toBeNull();
    expect(screen.getByText('Every question is answered.')).toBeVisible();
  });

  it('stays in the org’s open questions, which say it is answered', async () => {
    let waiting = [late];
    server.use(
      signedIn,
      http.get('/api/v1/orgs/:org/questions', () => HttpResponse.json(waiting)),
    );
    renderApp('/orgs/acme/questions');
    await userEvent.click(await screen.findByRole('button', { name: /^Reply to/ }));
    await userEvent.type(screen.getByLabelText(/^Answer/), 'It is, and');
    openStream();

    waiting = [];
    await afterAnswers(comeBackToTab);

    expect(screen.getByLabelText(/^Answer/)).toHaveValue('It is, and');
    const card = screen.getByRole('article', { name: late.title });
    expect(within(card).getByText('Answered')).toBeVisible();

    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByText('No questions are waiting for an answer.')).toBeVisible();
  });
});

describe('answering a question publicly', () => {
  it('answers in the one form, for every contestant under a title, marks it answered and links the message to the announcement', async () => {
    const did = questionRoutes([question()], `${CONTEST_API}/organise/questions`);
    renderApp('/orgs/acme/contests/spring/questions');

    await userEvent.click(
      await screen.findByRole('button', { name: 'Reply to Input size?' }),
    );
    const form = await screen.findByRole('form', { name: 'Reply to Input size?' });
    expect(within(form).queryByRole('button', { name: /Answer publicly/ })).toBeNull();
    const readers = within(form).getByRole('radiogroup', {
      name: 'Who reads the answer',
    });
    expect(
      within(readers).getByRole('radio', { name: 'Only the asker' }),
    ).toBeChecked();
    expect(
      within(form).queryByRole('textbox', { name: 'Announcement title' }),
    ).toBeNull();

    await userEvent.click(
      within(readers).getByRole('radio', {
        name: 'Every contestant (posted as an announcement)',
      }),
    );
    expect(
      within(form).getByRole('textbox', { name: 'Announcement title' }),
    ).toHaveValue('Input size?');
    expect(
      within(form).getByRole('checkbox', { name: /Mark it answered/ }),
    ).toBeChecked();
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Answer' }),
      'Up to 10^5.',
    );
    await userEvent.click(
      within(form).getByRole('button', { name: 'Post the announcement' }),
    );

    await waitFor(() => expect(did).toEqual(['announce 1 Input size? mark true']));
    // Answered now, so folded with the answered ones.
    await userEvent.click(
      await screen.findByRole('button', { name: 'Show 1 answered question' }),
    );
    const link = await screen.findByRole('link', { name: '‘Input size?’' });
    expect(link).toHaveAttribute(
      'href',
      '/orgs/acme/contests/spring/announcements#announcement-4',
    );
    expect(link.closest('p')).toHaveTextContent(
      'Answered publicly in the announcement ‘Input size?’',
    );
  });

  it('leaves the question open when told to', async () => {
    const did = questionRoutes([question()], `${CONTEST_API}/organise/questions`);
    renderApp('/orgs/acme/contests/spring/questions');

    await userEvent.click(
      await screen.findByRole('button', { name: 'Reply to Input size?' }),
    );
    const form = await screen.findByRole('form', { name: 'Reply to Input size?' });
    await userEvent.click(
      within(form).getByRole('radio', {
        name: 'Every contestant (posted as an announcement)',
      }),
    );
    await userEvent.click(
      within(form).getByRole('checkbox', { name: /Mark it answered/ }),
    );
    await userEvent.type(
      within(form).getByRole('textbox', { name: 'Answer' }),
      'Soon.',
    );
    await userEvent.click(
      within(form).getByRole('button', { name: 'Post the announcement' }),
    );

    await waitFor(() => expect(did).toEqual(['announce 1 Input size? mark false']));
  });
});

describe("a contest's questions, for its organisers", () => {
  it('names the contestant who asked each one', async () => {
    questionRoutes(
      [question({ asker: 'contestant0e000000000040008000000000000020' })],
      `${CONTEST_API}/organise/questions`,
    );
    server.use(
      http.get(`${CONTEST_API}/organise/contestants`, () =>
        HttpResponse.json([organisedContestant({ display_name: 'Red' })]),
      ),
    );
    renderApp('/orgs/acme/contests/spring/questions');

    const open = await screen.findByRole('list', { name: 'Open questions' });
    const box = within(open).getByRole('article', { name: 'Input size?' });
    await waitFor(() =>
      expect(
        within(box).getAllByRole('listitem')[0]?.querySelector('strong'),
      ).toHaveTextContent('Red'),
    );
    expect(within(box).getByText(/^Open, waiting /)).toBeVisible();
  });

  it('says which task a question is about by its title, as the task’s settings give it', async () => {
    questionRoutes([question({ task: 'sum' })], `${CONTEST_API}/organise/questions`);
    server.use(
      http.get(`${CONTEST_API}/tasks/:task/request`, () =>
        HttpResponse.json(taskRequestOf({ name: 'Sum of two' }, 'token-task-yaml')),
      ),
    );
    renderApp('/orgs/acme/contests/spring/questions');

    const box = await screen.findByRole('article', { name: 'Input size?' });
    expect(await within(box).findByText('About task Sum of two')).toBeVisible();
  });

  it('puts the open ones first, folds the answered away, and reopens one', async () => {
    const did = questionRoutes(
      [
        question({ number: 1, title: 'Old answered', answered: true, closed: true }),
        question({
          number: 2,
          title: 'Waiting less',
          asked_at: '2026-09-12T09:20:00Z',
        }),
        question({
          number: 3,
          title: 'Waiting long',
          asked_at: '2026-09-12T09:05:00Z',
        }),
      ],
      `${CONTEST_API}/organise/questions`,
    );
    renderApp('/orgs/acme/contests/spring/questions');

    const open = await screen.findByRole('list', { name: 'Open questions' });
    const titles = within(open)
      .getAllByRole('heading', { level: 3 })
      .map((heading) => heading.textContent);
    expect(titles).toEqual(['Waiting long', 'Waiting less']);
    expect(screen.queryByText('Old answered')).toBeNull();

    await userEvent.click(
      screen.getByRole('button', { name: 'Show 1 answered question' }),
    );
    const answered = screen.getByRole('list', { name: 'Answered questions' });
    expect(within(answered).getByText('Old answered')).toBeVisible();
    expect(
      within(within(answered).getByRole('article', { name: 'Old answered' })).getByText(
        'Answered',
      ),
    ).toBeVisible();
    expect(screen.queryByRole('button', { name: /^Unmark/ })).toBeNull();
    await userEvent.click(
      within(answered).getByRole('button', { name: 'Reopen Old answered' }),
    );

    await waitFor(() => expect(did).toEqual(['reopen 1']));
    await waitFor(() =>
      expect(
        within(screen.getByRole('list', { name: 'Open questions' })).getByText(
          'Old answered',
        ),
      ).toBeVisible(),
    );
  });
});
