import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { http, HttpResponse } from 'msw';
import { expectAskedToLeave, expectLeavesAtOnce } from '@/test/leave';
import { renderApp } from '@/test/render';
import { afterAnswers, problem, server, signedIn } from '@/test/server';
import {
  CONTEST_API,
  TASK_API,
  files,
  publicationList,
  repoFiles,
  settingsOf,
  taskList,
  taskState,
  fileContent,
} from '@/test/organiser';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';

/** The contest's Settings page, which holds its settings as stored below its form. */
const CONTEST_SETTINGS = '/orgs/acme/contests/spring/settings';
const CONTEST_FILE = `${CONTEST_API}/files/:path`;

/** The part of a Settings page that holds the settings as stored. */
async function stored(): Promise<HTMLElement> {
  return screen.findByRole('region', { name: 'The settings as stored' });
}

describe("a contest's stored settings, on its Settings page", () => {
  it('shows them under the form, to read, with where they are changed and every change to them', async () => {
    server.use(
      signedIn,
      taskList,
      ...repoFiles,
      http.get(`${CONTEST_API}/history`, () =>
        HttpResponse.json([
          {
            version: 'b2',
            message: 'Open the contest',
            author: 'kenny',
            author_id: 7,
            at: '2026-09-12T09:00:00Z',
          },
          {
            version: 'a1',
            message: 'Make the contest',
            author: 'kenny',
            author_id: 7,
            at: '2026-09-11T09:00:00Z',
          },
        ]),
      ),
    );
    const user = userEvent.setup();
    renderApp(CONTEST_SETTINGS);

    const part = await stored();
    const settings = await within(part).findByRole('textbox', {
      name: 'The contest’s settings',
    });
    expect(settings).toHaveValue(files['contest.yaml']?.content);
    expect(settings).toHaveAttribute('readonly');
    expect(within(part).queryByRole('button', { name: 'Save' })).toBeNull();
    expect(
      within(part).getByRole('link', { name: 'How people enter' }),
    ).toHaveAttribute('href', '/orgs/acme/contests/spring/entry');
    expect(within(part).queryByRole('link', { name: 'Settings' })).toBeNull();
    expect(part).toHaveTextContent('and the rest in the form above.');
    await user.click(within(part).getByRole('button', { name: 'Every change' }));
    const changes = await within(part).findByRole('list', {
      name: 'Changes to the settings',
    });
    expect(within(changes).getAllByRole('listitem')[0]).toHaveTextContent(
      'Open the contest',
    );
    expect(within(changes).getAllByRole('listitem')[0]).toHaveTextContent(
      'as they are now',
    );
    expect(
      within(changes).getAllByRole('button', { name: /^Read the settings/ }),
    ).toHaveLength(1);
  });

  /** The settings with an older version to restore, which asks first; each restore's body. */
  function restorable() {
    const sent: unknown[] = [];
    server.use(
      signedIn,
      taskList,
      ...repoFiles,
      http.get(`${CONTEST_API}/history`, () =>
        HttpResponse.json([
          {
            version: 'b2',
            message: 'Open',
            author: 'kenny',
            author_id: 7,
            at: '2026-09-12T09:00:00Z',
          },
          {
            version: 'a1',
            message: 'Make',
            author: 'kenny',
            author_id: 7,
            at: '2026-09-11T09:00:00Z',
          },
        ]),
      ),
      http.post(`${CONTEST_API}/files/:path/rollback`, async ({ request }) => {
        const body = (await request.json()) as { confirm: boolean };
        sent.push(body);
        return body.confirm
          ? HttpResponse.json({ version: 'c3c3c3c3', notes: [] })
          : problem(409, 'confirmation_required', {
              detail: 'The contest is running. Save this change now?',
              changes: ['The contest ends later.'],
              asked: 'b2:1',
            });
      }),
    );
    return sent;
  }

  it('restores an older version as a new change once the server’s question is answered', async () => {
    const sent = restorable();
    const user = userEvent.setup();
    renderApp(CONTEST_SETTINGS);

    const part = await stored();
    await user.click(await within(part).findByRole('button', { name: 'Every change' }));
    const changes = await within(part).findByRole('list', {
      name: 'Changes to the settings',
    });
    expect(within(changes).getAllByRole('button', { name: /^Restore/ })).toHaveLength(
      1,
    );
    await user.click(
      within(changes).getByRole('button', { name: /^Restore the settings/ }),
    );
    await user.click(
      await within(changes).findByRole('button', { name: 'Save the change' }),
    );

    expect(await within(changes).findByRole('status')).toHaveTextContent(
      'Saved as version c3c3c3c.',
    );
    expect(sent).toEqual([
      { version: 'a1', token: expect.any(String) as string, confirm: false },
      {
        version: 'a1',
        token: expect.any(String) as string,
        confirm: true,
        asked: 'b2:1',
      },
    ]);
  });

  it('restores nothing while something typed in the form above is not saved, and says why', async () => {
    const sent = restorable();
    const user = userEvent.setup();
    renderApp(CONTEST_SETTINGS);
    const part = await stored();
    await user.click(await within(part).findByRole('button', { name: 'Every change' }));
    const restore = await within(part).findByRole('button', { name: /^Restore/ });
    const name = await screen.findByRole('textbox', { name: 'Name' });

    await user.type(name, ' 2026');
    await user.click(restore);

    expect(restore).toHaveAccessibleDescription(
      'Save your changes on this page first. Restoring a version would lose them.',
    );
    expect(name).toHaveValue('Spring 2026');
    expect(sent).toEqual([]);

    await user.type(name, '{Backspace>5/}');
    // One asked about before more is typed waits too.
    await user.click(within(part).getByRole('button', { name: /^Restore/ }));
    await within(part).findByRole('button', { name: 'Save the change' });
    await user.type(name, '!');
    expect(within(part).queryByRole('button', { name: 'Save the change' })).toBeNull();
  });

  it('scrolls to them from View file once the form above them has loaded', async () => {
    const scrolled: Element[] = [];
    const scroll = vi
      .spyOn(Element.prototype, 'scrollIntoView')
      .mockImplementation(function (this: Element) {
        scrolled.push(this);
      });
    try {
      server.use(signedIn, taskList, ...repoFiles);
      const user = userEvent.setup();
      renderApp(CONTEST_SETTINGS);

      await screen.findByRole('button', { name: 'Save settings' });
      const view = screen.getByRole('link', { name: 'View file' });
      expect(view).toHaveAttribute('href', `${CONTEST_SETTINGS}#file`);
      expect(scrolled).toEqual([]);
      await user.click(view);

      await waitFor(() => expect(scrolled).toContain(document.getElementById('file')));
      expect(document.getElementById('file')).toHaveAccessibleName(
        'The settings as stored',
      );
    } finally {
      scroll.mockRestore();
    }
  });
});

describe("a contest's stored settings that cannot be read", () => {
  it('says why they would not open, with a way to try again', async () => {
    server.use(
      signedIn,
      taskList,
      http.get(CONTEST_FILE, () =>
        problem(404, 'not_found', { detail: 'contest.yaml is not in the contest.' }),
      ),
      ...repoFiles,
    );
    renderApp(`${CONTEST_SETTINGS}#file`);

    const part = await stored();
    expect(await within(part).findByText('Couldn’t load')).toBeVisible();
    expect(within(part).getByRole('button', { name: /Try again/ })).toBeVisible();
  });
});

/**
 * The contest's settings as they are when the pages cannot read them: no
 * longer YAML, so its admin fixes them as text on its Settings page.
 */
const BROKEN = fileContent({
  path: 'contest.yaml',
  content: 'name: Spring\nstart: [\n',
  token: 'token-broken',
});

/** The contest's settings as the forms read them: not as settings. */
const UNREADABLE = http.get(`${CONTEST_API}/settings`, () =>
  HttpResponse.json(settingsOf(null)),
);

/** The contest with its settings broken, each read counted as `reads` says. */
function brokenContest(reads: { count: number } = { count: 0 }) {
  return [
    UNREADABLE,
    http.get(CONTEST_FILE, ({ params }) => {
      if (params['path'] !== 'contest.yaml') return undefined;
      reads.count += 1;
      return HttpResponse.json(BROKEN);
    }),
  ];
}

/** The text to fix the settings in, once the page has offered it. */
async function settingsText(): Promise<HTMLElement> {
  return within(await stored()).findByRole('textbox', { name: 'contest.yaml' });
}

/** The panel that says someone else saved first, once a save has met it. */
async function conflict(): Promise<HTMLElement> {
  const said = await within(await stored()).findByText(
    'Someone else changed these settings since you opened it.',
  );
  return said.closest('[role="alert"]') as HTMLElement;
}

function saveButton(): HTMLElement {
  return within(
    screen.getByRole('region', { name: 'The settings as stored' }),
  ).getByRole('button', { name: 'Save' });
}

describe("saving the contest's settings as text", () => {
  it('sends the text with the token it was read with, and shows the new version', async () => {
    let sent: unknown = null;
    const reads = { count: 0 };
    server.use(
      signedIn,
      taskList,
      ...brokenContest(reads),
      ...repoFiles,
      http.put(CONTEST_FILE, async ({ request }) => {
        sent = await request.json();
        return HttpResponse.json({ version: '9f8e7d6c5b4a39281706', notes: [] });
      }),
    );
    renderApp(`${CONTEST_SETTINGS}#file`);

    const editor = await settingsText();
    const before = reads.count;
    expect(saveButton()).toBeDisabled();
    await userEvent.type(editor, ']\n');
    expect(
      screen.getByText('Not saved yet: leaving this page loses these changes.'),
    ).toBeVisible();
    await userEvent.click(saveButton());

    const saved = await screen.findByText(/Saved as version/);
    expect(saved).toHaveTextContent('Saved as version 9f8e7d6.');
    expect(saved.closest('[role="status"]')).toHaveFocus();
    expect(sent).toEqual({
      content: 'name: Spring\nstart: [\n]\n',
      encoding: 'utf-8',
      token: 'token-broken',
      confirm: false,
    });
    await expect.poll(() => reads.count).toBeGreaterThan(before);
  });

  it('asks before leaving with the text changed and not saved', async () => {
    server.use(signedIn, taskList, ...brokenContest({ count: 0 }), ...repoFiles);
    const { router } = renderApp(`${CONTEST_SETTINGS}#file`);

    const editor = await settingsText();
    await userEvent.type(editor, ']');
    await expectAskedToLeave(router, 'Your changes to the settings');
    await userEvent.type(editor, '{Backspace}');
    await expectLeavesAtOnce(router);
  });

  it('holds the text still until the saved settings have been read again', async () => {
    let reads = 0;
    let readAgain = () => {};
    const held = new Promise<void>((resolve) => {
      readAgain = resolve;
    });
    let saved = false;
    server.use(
      signedIn,
      taskList,
      http.get(CONTEST_FILE, async ({ params }) => {
        if (params['path'] !== 'contest.yaml') return undefined;
        reads += 1;
        if (saved) await held;
        return HttpResponse.json(BROKEN);
      }),
      UNREADABLE,
      ...repoFiles,
      http.put(CONTEST_FILE, () => {
        saved = true;
        return HttpResponse.json({ version: '9f8e7d6c5b4a39281706', notes: [] });
      }),
    );
    renderApp(CONTEST_SETTINGS);

    await userEvent.type(await settingsText(), 'x\n');
    await userEvent.click(saveButton());
    await screen.findByText(/Saved as version/);

    expect(screen.getByRole('textbox', { name: 'contest.yaml' })).toHaveAttribute(
      'readonly',
    );
    expect(saveButton()).toBeDisabled();

    readAgain();
    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: 'contest.yaml' })).not.toHaveAttribute(
        'readonly',
      ),
    );
    expect(reads).toBeGreaterThan(1);
  });
});

describe('settings someone else saved first', () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  const THEIRS = {
    ...BROKEN,
    content: 'name: Spring 2026\nstart: [\n',
    token: 'token-theirs',
  };

  /** The settings, theirs once the first save is refused as a conflict; `sent` holds each save. */
  function conflicting() {
    let theirs = false;
    const sent: { content: string; token: string }[] = [];
    server.use(
      signedIn,
      taskList,
      http.get(CONTEST_FILE, ({ params }) =>
        params['path'] === 'contest.yaml'
          ? HttpResponse.json(theirs ? THEIRS : BROKEN)
          : undefined,
      ),
      UNREADABLE,
      ...repoFiles,
      http.put(CONTEST_FILE, async ({ request }) => {
        const body = (await request.json()) as { content: string; token: string };
        sent.push(body);
        if (!theirs) {
          theirs = true;
          return problem(409, 'conflict', {
            detail: 'The file changed since it was read.',
          });
        }
        if (body.token !== 'token-theirs') return problem(409, 'conflict');
        return HttpResponse.json({ version: '1a2b3c4d5e6f', notes: [] });
      }),
    );
    return sent;
  }

  it('shows both versions, and goes on from theirs keeping one’s own text to copy', async () => {
    conflicting();
    const user = userEvent.setup();
    renderApp(CONTEST_SETTINGS);

    await user.type(await settingsText(), 'mine');
    await user.click(saveButton());

    const alert = await conflict();
    expect(alert).toHaveFocus();
    expect(
      await within(alert).findByRole('textbox', {
        name: 'Their version, as it is now',
      }),
    ).toHaveValue(THEIRS.content);
    expect(within(alert).getByRole('textbox', { name: 'Your version' })).toHaveValue(
      'name: Spring\nstart: [\nmine',
    );

    await user.click(
      within(alert).getByRole('button', { name: 'Continue from theirs' }),
    );

    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: 'contest.yaml' })).toHaveValue(
        THEIRS.content,
      ),
    );
    expect(
      screen.getByRole('textbox', { name: 'Your text from before, to copy from' }),
    ).toHaveValue('name: Spring\nstart: [\nmine');
  });

  it('keeps the text, and does not spin, when the tab comes back after they saved, and meets theirs at the save', async () => {
    const sent = conflicting();
    renderApp(CONTEST_SETTINGS);
    const editor = await settingsText();
    openStream();
    await userEvent.type(editor, 'mine');

    // Their save lands while this tab is in the background.
    server.use(
      http.get(CONTEST_FILE, ({ params }) =>
        params['path'] === 'contest.yaml' ? HttpResponse.json(THEIRS) : undefined,
      ),
    );
    await afterAnswers(comeBackToTab);

    const text = screen.getByRole('textbox', { name: 'contest.yaml' });
    expect(text).toHaveValue('name: Spring\nstart: [\nmine');
    expect(text).not.toHaveAttribute('readonly');
    const save = saveButton();
    expect(save).not.toHaveAttribute('data-loading');

    await userEvent.click(save);
    const alert = await conflict();
    expect(
      await within(alert).findByRole('textbox', {
        name: 'Their version, as it is now',
      }),
    ).toHaveValue(THEIRS.content);
    expect(sent[0]).toMatchObject({ token: 'token-broken' });
  });

  it('saves one’s own over theirs only after a warning', async () => {
    const sent = conflicting();
    const user = userEvent.setup();
    renderApp(`${CONTEST_SETTINGS}#file`);

    await user.type(await settingsText(), 'mine');
    await user.click(saveButton());
    const alert = await conflict();
    await user.click(
      await within(alert).findByRole('button', { name: 'Save yours over theirs' }),
    );
    const dialog = await screen.findByRole('dialog', {
      name: 'Save yours over theirs?',
    });
    expect(dialog).toHaveTextContent('Their change to these settings is thrown away');
    await user.click(
      within(dialog).getByRole('button', { name: 'Save yours over theirs' }),
    );

    expect(await screen.findByText(/Saved as version/)).toBeVisible();
    expect(sent[1]).toMatchObject({
      content: 'name: Spring\nstart: [\nmine',
      token: 'token-theirs',
    });
  });
});

describe('fixing settings that do not read', () => {
  const TASK_SAVE = `${TASK_API}/save`;

  it('offers an admin the contest’s settings as text while the server refuses them as they are', async () => {
    server.use(
      signedIn,
      taskList,
      http.get(`${CONTEST_API}/organise/tasks`, () =>
        problem(422, 'invalid_definition', {
          errors: [
            {
              path: ['registration', 'invite_only'],
              message: 'invite_only is retired: say who enters with registration.ways.',
            },
          ],
        }),
      ),
      ...repoFiles,
    );
    renderApp(`${CONTEST_SETTINGS}#file`);

    const part = await stored();
    expect(
      await within(part).findByText(
        'These settings cannot be read, so the pages cannot change them.',
      ),
    ).toBeVisible();
    expect(within(part).getByRole('list', { name: 'Errors' })).toHaveTextContent(
      'invite_only is retired',
    );
    expect(
      within(part).getByRole('textbox', { name: 'contest.yaml' }),
    ).not.toHaveAttribute('readonly');
    expect(within(part).getByRole('button', { name: 'Save' })).toBeVisible();
  });

  it('leads from the form that cannot read the settings to where they are fixed', async () => {
    server.use(signedIn, taskList, ...brokenContest(), ...repoFiles);
    renderApp(CONTEST_SETTINGS);

    expect(
      await screen.findByText(
        'These settings cannot be read, so they cannot be changed here.',
        {
          exact: false,
        },
      ),
    ).toBeVisible();
    expect(screen.getByRole('link', { name: 'the stored settings' })).toHaveAttribute(
      'href',
      `${CONTEST_SETTINGS}#file`,
    );
  });

  it("names each admin-only key a save of a task's file changed, on the file's own card", async () => {
    server.use(
      signedIn,
      taskState,
      publicationList,
      ...repoFiles,
      http.post(TASK_SAVE, () =>
        problem(403, 'admin_only', {
          detail: 'Only an admin may change statement.md.',
          keys: ['statement.md'],
        }),
      ),
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    fireEvent.change(await screen.findByRole('textbox', { name: 'Statement source' }), {
      target: { value: 'x' },
    });
    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Only an admin may change statement.md.');
    expect(
      within(
        within(alert).getByRole('list', { name: 'What stands in the way' }),
      ).getByText('statement.md'),
    ).toBeVisible();
  });
});
