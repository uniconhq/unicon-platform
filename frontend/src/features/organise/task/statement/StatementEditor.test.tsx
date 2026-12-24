import { partTransfer, partTransport } from '@/test/part-uploads';
import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@/test/user-event';
import { delay, http, HttpResponse } from 'msw';
import { renderApp } from '@/test/render';
import { expectAskedToLeave } from '@/test/leave';
import { problem, server, signedIn, signedInAs } from '@/test/server';
import {
  TASK_API,
  publicationList,
  publishedTask,
  repoFiles,
  taskState,
  unchanged,
  fileContent,
  published,
  treeEntry,
} from '@/test/organiser';
import { comeBackToTab, fakeLiveStream, openStream, realLiveStream } from '@/test/live';

const STATEMENT = '# Sum\n\nWrite the sum of two numbers.\n';

/** A change of the task's one save, as it goes. */
type Change = {
  path: string;
  token: string | null;
  content?: string | null;
  encoding: string;
  remove: boolean;
};
type Save = {
  changes: Change[];
  confirm: boolean;
  asked?: string;
  keep_as_draft: boolean;
};

/**
 * The statement and the task's one save, answered by `answer`: `sent` holds
 * each save, and `puts` every write of one file, which no save makes.
 */
function statementBackend(
  answer: () => Response,
  upload: { size: number; digest: string } | null = null,
) {
  const sent: Save[] = [];
  const puts: unknown[] = [];
  server.use(
    ...partTransport(`${TASK_API}/organise/part-uploads`),
    signedIn,
    taskState,
    publicationList,
    http.get(`${TASK_API}/files/:path`, ({ params }) =>
      params['path'] === 'statement.md'
        ? HttpResponse.json(
            fileContent({
              path: 'statement.md',
              content: STATEMENT,
              token: 'token-statement',
              upload,
            }),
          )
        : undefined,
    ),
    http.post(`${TASK_API}/save`, async ({ request }) => {
      sent.push((await request.json()) as Save);
      return answer();
    }),
    http.put(`${TASK_API}/files/:path`, async ({ request }) => {
      puts.push(await request.json());
      return HttpResponse.json(published());
    }),
    ...repoFiles,
  );
  return { sent, puts };
}

describe('the statement beside its preview', { timeout: 20_000 }, () => {
  it('shows a statement that is an upload by its size and digest, never as text', async () => {
    statementBackend(() => HttpResponse.json({}), { size: 40, digest: 'c'.repeat(64) });
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    // The statement is a card of the task's whole page, which takes its reads first.
    const shown = await screen.findByRole('region', { name: 'Uploaded statement.md' });
    expect(within(shown).getByText('c'.repeat(64))).toBeVisible();
    expect(screen.queryByRole('textbox', { name: 'Statement source' })).toBeNull();
  });

  it('lets an admin edit the statement and shows it as contestants will', async () => {
    const { sent, puts } = statementBackend(() => HttpResponse.json(published()));
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    const preview = screen.getByRole('region', { name: 'What contestants see' });
    expect(within(preview).getByRole('heading', { name: 'Sum' })).toBeVisible();

    fireEvent.change(source, { target: { value: '# Sum of two\n\nAdd **both**.\n' } });
    expect(within(preview).getByRole('heading', { name: 'Sum of two' })).toBeVisible();
    expect(within(preview).getByText('both').tagName).toBe('STRONG');
    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));

    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    // The statement alone goes through the task's one save, as with pictures.
    expect(sent).toEqual([
      {
        changes: [
          {
            path: 'statement.md',
            token: 'token-statement',
            content: '# Sum of two\n\nAdd **both**.\n',
            encoding: 'utf-8',
            remove: false,
          },
        ],
        confirm: false,
        keep_as_draft: false,
      },
    ]);
    expect(puts).toEqual([]);
  });

  it('asks before leaving with changes not saved, and leaves at once after the save', async () => {
    statementBackend(() => HttpResponse.json(published()));
    // The statement as saved is read back with its new token.
    let saved: { content: string; token: string } | null = null;
    server.use(
      ...partTransport(`${TASK_API}/organise/part-uploads`),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        const body = (await request.json()) as Save;
        saved = { content: body.changes[0]?.content ?? '', token: 'token-saved' };
        return HttpResponse.json(published());
      }),
      http.get(`${TASK_API}/files/:path`, ({ params }) =>
        params['path'] === 'statement.md' && saved !== null
          ? HttpResponse.json(
              fileContent({
                path: 'statement.md',
                ...saved,
                version: '4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a0b1c2d3e',
              }),
            )
          : undefined,
      ),
    );
    const away = '/orgs/acme/contests/spring';
    const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    const page = router.state.location.pathname;
    fireEvent.change(source, { target: { value: '# Sum of two\n' } });
    await act(() => router.navigate(away));
    const asking = await screen.findByRole('dialog', { name: 'Leave without saving?' });
    expect(asking).toHaveTextContent('Your changes to the statement are not saved.');
    await userEvent.click(within(asking).getByRole('button', { name: 'Stay' }));
    expect(router.state.location.pathname).toBe(page);

    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
    await screen.findByText('Saved and published as publication 3.');
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled(),
    );
    await act(() => router.navigate(away));
    await waitFor(() => expect(router.state.location.pathname).toBe(away));
    expect(screen.queryByRole('dialog', { name: 'Leave without saving?' })).toBeNull();
  });

  it('draws the task’s own pictures in the preview and says how to show one', async () => {
    statementBackend(() => HttpResponse.json({}));
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    const preview = screen.getByRole('region', { name: 'What contestants see' });
    fireEvent.change(source, {
      target: { value: '![the tree](public/tree.png) ![afar](https://a.test/x.png)\n' },
    });
    expect(within(preview).getByRole('img', { name: 'the tree' })).toHaveAttribute(
      'src',
      '/api/v1/orgs/acme/contests/spring/tasks/sum/public/tree.png',
    );
    expect(within(preview).getByRole('link', { name: 'afar' })).toBeVisible();
    expect(
      screen.getByText(/A picture shows where the statement has a line/),
    ).toBeVisible();
    expect(screen.getByRole('button', { name: 'Add a picture' })).toBeVisible();
  });

  describe('its pictures', () => {
    // jsdom makes no address for a file's bytes; each picture gets one of its own.
    const made = Object.getOwnPropertyDescriptor(URL, 'createObjectURL');
    const revoked = Object.getOwnPropertyDescriptor(URL, 'revokeObjectURL');
    beforeEach(() => {
      let made = 0;
      URL.createObjectURL = () => {
        made += 1;
        return `blob:picture-${String(made)}`;
      };
      URL.revokeObjectURL = () => undefined;
    });
    afterEach(() => {
      for (const [name, was] of [
        ['createObjectURL', made],
        ['revokeObjectURL', revoked],
      ] as const) {
        if (was === undefined) Reflect.deleteProperty(URL, name);
        else Object.defineProperty(URL, name, was);
      }
    });

    /**
     * The statement, its pictures under `public/` (`my-diagram.png` and
     * `old.png`, each read with its token, beside a `.gitkeep`) and the task's save, kept in
     * `saves`, answered by `answer` in turn.
     */
    function picturesBackend(answers: (() => Response)[] = []) {
      const { puts } = statementBackend(() => HttpResponse.json({}));
      const saves: Save[] = [];
      const pictures = ['public/my-diagram.png', 'public/old.png'];
      server.use(
        ...partTransport(`${TASK_API}/organise/part-uploads`),
        http.get(`${TASK_API}/tree`, ({ request }) =>
          new URL(request.url).searchParams.get('path') === 'public'
            ? HttpResponse.json(
                // The empty file an older task kept the folder with.
                [...pictures, 'public/.gitkeep'].map((path) =>
                  treeEntry({ path, size: path.endsWith('.gitkeep') ? 0 : 9 }),
                ),
              )
            : undefined,
        ),
        http.get(`${TASK_API}/files/:path`, ({ params }) => {
          const path = decodeURIComponent(String(params['path']));
          return pictures.includes(path)
            ? HttpResponse.json(
                fileContent({
                  path,
                  content: 'x',
                  token: `token-${path}`,
                  version: null,
                }),
              )
            : undefined;
        }),
        http.post(`${TASK_API}/save`, async ({ request }) => {
          saves.push((await request.json()) as Save);
          const answer = answers[saves.length - 1];
          return answer !== undefined
            ? answer()
            : HttpResponse.json(published({ number: 4 }));
        }),
      );
      return { puts, saves };
    }

    async function addPicture(user: ReturnType<typeof userEvent.setup>, file: File) {
      await user.click(screen.getByRole('button', { name: 'Add a picture' }));
      await user.upload(screen.getByLabelText('Picture'), file);
    }

    it('leaves a picture not saved with its own task when another task is opened', async () => {
      const { saves } = picturesBackend();
      const user = userEvent.setup();
      const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum');
      await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });
      await addPicture(user, new File(['PNG'], 'secret.png', { type: 'image/png' }));
      expect(screen.getByRole('listitem', { name: 'secret.png' })).toBeVisible();

      await act(() => router.navigate('/orgs/acme/contests/spring/tasks/max'));
      await user.click(
        await screen.findByRole('button', { name: 'Leave without saving' }),
      );

      expect(
        await screen.findByRole('textbox', { name: 'Statement source' }),
      ).toHaveValue(STATEMENT);
      await screen.findByRole('list', { name: 'Pictures' });
      expect(screen.queryByRole('listitem', { name: 'secret.png' })).toBeNull();
      expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled();
      expect(saves).toEqual([]);
    });

    it('stages a picture under a name of its own, draws it from its own bytes, and saves it with the statement in one save, leaving show as it is', async () => {
      const { puts, saves } = picturesBackend();
      const user = userEvent.setup();
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      const source = await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });

      await addPicture(
        user,
        new File(['PNGBYTES'], 'my diagram.png', { type: 'image/png' }),
      );

      // Nothing is saved until the statement is.
      expect(saves).toEqual([]);
      expect(source).toHaveValue(
        '# Sum\n\nWrite the sum of two numbers.\n\n![my diagram](public/my-diagram-2.png)\n',
      );
      expect(
        within(screen.getByRole('region', { name: 'What contestants see' })).getByRole(
          'img',
          { name: 'my diagram' },
        ),
      ).toHaveAttribute('src', 'blob:picture-1');
      const listed = screen.getByRole('list', { name: 'Pictures' });
      const added = within(listed).getByRole('listitem', { name: 'my-diagram-2.png' });
      expect(within(added).getByText('New')).toBeVisible();

      await user.click(screen.getByRole('button', { name: 'Save statement' }));

      expect(
        await screen.findByText('Saved and published as publication 4.'),
      ).toBeVisible();
      expect(puts).toEqual([]);
      expect(saves).toEqual([
        {
          changes: [
            {
              path: 'statement.md',
              token: 'token-statement',
              content:
                '# Sum\n\nWrite the sum of two numbers.\n\n![my diagram](public/my-diagram-2.png)\n',
              encoding: 'utf-8',
              remove: false,
            },
            {
              path: 'public/my-diagram-2.png',
              token: null,
              content: btoa('PNGBYTES'),
              encoding: 'base64',
              remove: false,
            },
          ],
          confirm: false,
          keep_as_draft: false,
        },
      ]);
    });

    it('answers a save with pictures as any save of the task, a confirmation it asks for included', async () => {
      const { saves } = picturesBackend([
        () =>
          problem(409, 'confirmation_required', {
            changes: [],
            regrades: 0,
            ...unchanged,
            reading: [
              'The statement changes.',
              'The pictures and files beside the statement change.',
            ],
          }),
      ]);
      const user = userEvent.setup();
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });

      await addPicture(user, new File(['GIF89a'], 'tree.gif', { type: 'image/gif' }));
      await user.click(screen.getByRole('button', { name: 'Save statement' }));

      const asked = await screen.findByRole('alert');
      expect(asked).toHaveTextContent(
        'What contestants readThe statement changes.The pictures and files beside the statement change.',
      );
      await user.click(within(asked).getByRole('button', { name: /Publish/ }));

      expect(
        await screen.findByText('Saved and published as publication 4.'),
      ).toBeVisible();
      expect(saves.map((save) => save.confirm)).toEqual([false, true]);
      expect(saves[1]?.changes.map((change) => change.path)).toEqual([
        'statement.md',
        'public/tree.gif',
      ]);
    });

    it('sends a larger picture through the upload door once, though the save asks before it publishes', async () => {
      const { saves } = picturesBackend([
        () =>
          problem(409, 'confirmation_required', {
            changes: [],
            regrades: 0,
            ...unchanged,
            reading: ['The pictures and files beside the statement change.'],
          }),
      ]);
      const slots: unknown[] = [];
      server.use(
        ...partTransport(`${TASK_API}/organise/part-uploads`),
        http.post(`${TASK_API}/organise/part-uploads`, async ({ request }) => {
          slots.push(await request.json());
          return HttpResponse.json(
            partTransfer(`upload-${String(slots.length)}`, 'stored'),
            { status: 201 },
          );
        }),
        http.post(`${TASK_API}/organise/part-uploads/:upload/finish`, ({ params }) =>
          HttpResponse.json({
            id: String(params['upload']),
            input: '',
            filename: 'photo.png',
            content_type: 'image/png',
            size: 300 * 1024,
            sha256: 'a'.repeat(64),
            status: 'verified',
          }),
        ),
      );
      const user = userEvent.setup();
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });

      await addPicture(
        user,
        new File(['x'.repeat(300 * 1024)], 'photo.png', { type: 'image/png' }),
      );
      await user.click(screen.getByRole('button', { name: 'Save statement' }));
      await user.click(
        within(await screen.findByRole('alert')).getByRole('button', {
          name: 'Publish the change',
        }),
      );

      expect(
        await screen.findByText('Saved and published as publication 4.'),
      ).toBeVisible();
      expect(slots).toHaveLength(1);
      expect(saves.map((save) => save.changes[1])).toMatchObject([
        { path: 'public/photo.png', upload: 'upload-1' },
        { path: 'public/photo.png', upload: 'upload-1' },
      ]);
    });

    it('refuses in words a file that is not a picture the page can show, or is larger than 10 MB', async () => {
      const { saves } = picturesBackend();
      // A file dropped on the box is not held to what its picker offers.
      const user = userEvent.setup({ applyAccept: false });
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      const source = await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });

      await addPicture(
        user,
        new File(['%PDF'], 'notes.pdf', { type: 'application/pdf' }),
      );
      expect(
        await screen.findByText(
          'notes.pdf is not a picture this page can show. Choose a file ending in .apng, .avif, .bmp, .gif, .ico, .jpeg, .jpg, .png, .svg or .webp.',
        ),
      ).toBeVisible();

      const big = new File(['x'], 'huge.png', { type: 'image/png' });
      Object.defineProperty(big, 'size', { value: 10 * 1024 * 1024 + 1 });
      await user.upload(screen.getByLabelText('Picture'), big);
      expect(
        await screen.findByText(
          'huge.png is larger than 10 MB, the most a picture may be. Make it smaller first.',
        ),
      ).toBeVisible();

      expect(source).toHaveValue(STATEMENT);
      expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled();
      expect(saves).toEqual([]);
    });

    it('lists the pictures, says which the statement does not show, and takes one out with the statement’s save', async () => {
      const { saves } = picturesBackend();
      const user = userEvent.setup();
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      const source = await screen.findByRole('textbox', { name: 'Statement source' });
      fireEvent.change(source, {
        target: { value: `${STATEMENT}\n![diagram](public/my-diagram.png)\n` },
      });

      const listed = await screen.findByRole('list', { name: 'Pictures' });
      const shown = within(listed).getByRole('listitem', { name: 'my-diagram.png' });
      const old = within(listed).getByRole('listitem', { name: 'old.png' });
      expect(shown).not.toHaveTextContent('Not shown');
      expect(old).toHaveTextContent('Not shown in the statement.');
      // A file whose name starts with a dot is no picture.
      expect(within(listed).getAllByRole('listitem')).toHaveLength(2);
      expect(listed).not.toHaveTextContent('.gitkeep');

      await user.click(within(old).getByRole('button', { name: 'Remove old.png' }));
      expect(within(old).getByText('To be removed')).toBeVisible();
      await user.click(screen.getByRole('button', { name: 'Save statement' }));

      expect(
        await screen.findByText('Saved and published as publication 4.'),
      ).toBeVisible();
      expect(saves[0]?.changes).toEqual([
        {
          path: 'statement.md',
          token: 'token-statement',
          content: `${STATEMENT}\n![diagram](public/my-diagram.png)\n`,
          encoding: 'utf-8',
          remove: false,
        },
        {
          path: 'public/old.png',
          token: 'token-public/old.png',
          remove: true,
          encoding: 'utf-8',
        },
      ]);
    });

    it('takes a staged picture back out, with its line, on Undo', async () => {
      const { saves } = picturesBackend();
      const user = userEvent.setup();
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      const source = await screen.findByRole('textbox', { name: 'Statement source' });
      await screen.findByRole('list', { name: 'Pictures' });

      await addPicture(user, new File(['PNG'], 'tree.png', { type: 'image/png' }));
      const listed = screen.getByRole('list', { name: 'Pictures' });
      await user.click(
        within(within(listed).getByRole('listitem', { name: 'tree.png' })).getByRole(
          'button',
          { name: 'Undo tree.png' },
        ),
      );

      expect(within(listed).queryByRole('listitem', { name: 'tree.png' })).toBeNull();
      expect(source).toHaveValue(STATEMENT);
      expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled();
      expect(saves).toEqual([]);
    });
  });

  it('shows a manager the statement read-only, with no way to save it', async () => {
    statementBackend(() => problem(403, 'admin_only', { keys: ['statement.md'] }));
    server.use(
      ...partTransport(`${TASK_API}/organise/part-uploads`),
      ...signedInAs('manager'),
    );
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');

    expect(
      await screen.findByRole('textbox', { name: 'Statement source' }),
    ).toHaveAttribute('readonly');
    expect(
      within(screen.getByRole('region', { name: 'Statement' })).getByText('Read only'),
    ).toBeVisible();
    expect(
      screen.queryByRole('button', { name: 'Save statement' }),
    ).not.toBeInTheDocument();
  });
});

describe('the statement while it is being edited', { timeout: 20_000 }, () => {
  beforeEach(fakeLiveStream);
  afterEach(realLiveStream);

  const MINE = '# Sum\n\nAdd the two numbers.\n';
  const THEIRS = '# Sum\n\nWrite the sum of two numbers, each up to 10^9.\n';

  /** The statement as stored, which someone else may save over, and the reads and saves of it. */
  function sharedStatement() {
    const stored = { content: STATEMENT, token: 'token-statement' };
    const asked = { reads: 0, states: 0 };
    const sent: { content: string; token: string }[] = [];
    const saves: Save[] = [];
    server.use(
      ...partTransport(`${TASK_API}/organise/part-uploads`),
      signedIn,
      http.get(TASK_API, () => {
        asked.states += 1;
        return HttpResponse.json(publishedTask);
      }),
      publicationList,
      http.get(`${TASK_API}/files/:path`, ({ params }) => {
        if (params['path'] !== 'statement.md') return undefined;
        asked.reads += 1;
        return HttpResponse.json(fileContent({ path: 'statement.md', ...stored }));
      }),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        const body = (await request.json()) as Save;
        saves.push(body);
        const change = body.changes[0];
        sent.push({ content: change?.content ?? '', token: change?.token ?? '' });
        return change?.token === stored.token
          ? HttpResponse.json(published())
          : problem(409, 'conflict');
      }),
      ...repoFiles,
    );
    return { stored, asked, sent, saves };
  }

  it('keeps the unsaved text, and does not spin, when the tab comes back', async () => {
    const { stored, asked } = sharedStatement();
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    openStream();
    fireEvent.change(source, { target: { value: MINE } });

    // Someone else saves the statement while this tab is in the background.
    stored.content = THEIRS;
    stored.token = 'token-theirs';
    const before = { ...asked };
    comeBackToTab();
    // The page reads again what it shows of the task, such as whether its
    // statement is written, in the same refetch that would read the
    // file again; the editor keeps what it is editing, the file unread.
    await waitFor(() => expect(asked.states).toBeGreaterThan(before.states));

    expect(asked.reads).toBe(before.reads);
    expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveValue(MINE);
    expect(
      screen.getByRole('textbox', { name: 'Statement source' }),
    ).not.toHaveAttribute('readonly');
    const save = screen.getByRole('button', { name: 'Save statement' });
    expect(save).not.toHaveAttribute('data-loading');
    expect(save).toBeEnabled();
  });

  it('still asks before leaving once the reader may not change the statement any more', async () => {
    sharedStatement();
    const { router } = renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    openStream();
    fireEvent.change(source, { target: { value: MINE } });

    server.use(http.get(TASK_API, () => problem(403, 'forbidden')));
    comeBackToTab();

    await waitFor(() => expect(source).toHaveAttribute('readonly'));
    await expectAskedToLeave(router, 'Your changes to the statement');
  });

  it('meets someone else’s save at the save as any save of the task does, and saves mine over theirs after a warning', async () => {
    const { stored, sent } = sharedStatement();
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    openStream();
    fireEvent.change(source, { target: { value: MINE } });
    stored.content = THEIRS;
    stored.token = 'token-theirs';
    comeBackToTab();

    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));

    const merge = await screen.findByRole('alert');
    expect(merge).toHaveTextContent(
      'Since you started, someone else changed a file this save also changes.',
    );
    const row = within(merge).getByRole('radiogroup', { name: 'Statement' });
    expect(row).toHaveTextContent('Yours: Your text');
    expect(sent).toEqual([expect.objectContaining({ token: 'token-statement' })]);
    expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveValue(MINE);

    await userEvent.click(
      within(merge).getByRole('button', { name: 'Save yours over theirs' }),
    );
    await userEvent.click(
      within(
        await screen.findByRole('dialog', { name: 'Save yours over theirs?' }),
      ).getByRole('button', { name: 'Save yours over theirs' }),
    );
    expect(
      await screen.findByText('Saved and published as publication 3.'),
    ).toBeVisible();
    expect(sent.at(-1)).toEqual({ content: MINE, token: 'token-theirs' });
  });

  it('asks again about a confirmed save someone else’s beat, once it goes over theirs', async () => {
    const { stored } = sharedStatement();
    const sends: { token: string | null; confirm: boolean; asked?: string }[] = [];
    server.use(
      ...partTransport(`${TASK_API}/organise/part-uploads`),
      http.post(`${TASK_API}/save`, async ({ request }) => {
        const body = (await request.clone().json()) as Save;
        const token = body.changes[0]?.token ?? null;
        sends.push({ token, confirm: body.confirm, asked: body.asked });
        if (token !== stored.token) return problem(409, 'conflict');
        if (body.confirm) return HttpResponse.json(published());
        const asked = `${stored.token}:2`;
        // Someone else saves while the question is shown.
        stored.content = THEIRS;
        stored.token = 'token-theirs';
        return problem(409, 'confirmation_required', {
          changes: [],
          regrades: 0,
          ...unchanged,
          reading: ['The statement changes.'],
          asked,
        });
      }),
    );
    const user = userEvent.setup();
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    fireEvent.change(source, { target: { value: MINE } });

    await user.click(screen.getByRole('button', { name: 'Save statement' }));
    await user.click(
      await within(await screen.findByRole('alert')).findByRole('button', {
        name: 'Publish the change',
      }),
    );
    const merge = await screen.findByRole('alert');
    await within(merge).findByRole('list', { name: 'Files that differ' });
    await user.click(
      within(merge).getByRole('button', { name: 'Save yours over theirs' }),
    );
    await user.click(
      within(
        await screen.findByRole('dialog', { name: 'Save yours over theirs?' }),
      ).getByRole('button', { name: 'Save yours over theirs' }),
    );

    expect(
      await within(await screen.findByRole('alert')).findByRole('button', {
        name: 'Publish the change',
      }),
    ).toBeVisible();
    expect(sends).toEqual([
      { token: 'token-statement', confirm: false, asked: undefined },
      { token: 'token-statement', confirm: true, asked: 'token-statement:2' },
      { token: 'token-theirs', confirm: false, asked: undefined },
    ]);
  });

  describe('while the save’s packages are prepared', () => {
    /** A save whose packages are ready once `publish` is called, its text written before. */
    function preparedStatement() {
      const statement = sharedStatement();
      const { stored } = statement;
      let status = 'preparing';
      server.use(
        http.get(`${TASK_API}/files/:path`, ({ params }) =>
          decodeURIComponent(String(params['path'])) === 'public/old.png'
            ? HttpResponse.json(
                fileContent({
                  path: 'public/old.png',
                  content: '',
                  token: 'token-old',
                }),
              )
            : undefined,
        ),
        http.get(`${TASK_API}/tree`, ({ request }) =>
          new URL(request.url).searchParams.get('path') === 'public'
            ? HttpResponse.json([
                treeEntry({ path: 'public/old.png', token: 'token-old' }),
              ])
            : undefined,
        ),
        http.post(`${TASK_API}/save`, async ({ request }) => {
          const body = (await request.json()) as Save;
          statement.sent.push({
            content: body.changes[0]?.content ?? '',
            token: body.changes[0]?.token ?? '',
          });
          stored.content = body.changes[0]?.content ?? '';
          stored.token = `token-${String(statement.sent.length)}`;
          return HttpResponse.json({ preparation: 'one' });
        }),
        http.get(`${TASK_API}/preparation`, () =>
          HttpResponse.json({
            id: 'one',
            status,
            reason: null,
            result: status === 'ready' ? published() : null,
          }),
        ),
      );
      const publish = async () => {
        status = 'ready';
        await screen.findByText('Saved and published as publication 3.', undefined, {
          timeout: 5_000,
        });
      };
      return { ...statement, publish };
    }

    const source = () => screen.getByRole('textbox', { name: 'Statement source' });

    async function saveDraft() {
      renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
      await screen.findByRole('textbox', { name: 'Statement source' });
      fireEvent.change(source(), { target: { value: MINE } });
      await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
      await screen.findByText('Preparing packages…');
      await waitFor(() => expect(source()).not.toHaveAttribute('readonly'));
    }

    it('keeps the text typed and the pictures changed meanwhile, and saves them over its own', async () => {
      const { sent, publish } = preparedStatement();
      await saveDraft();
      expect(screen.getByRole('button', { name: 'Save statement' })).toBeDisabled();

      const field = source();
      fireEvent.change(field, { target: { value: `${MINE}More.\n` } });
      await userEvent.click(
        await screen.findByRole('button', { name: 'Remove old.png' }),
      );
      await screen.findByRole('button', { name: 'Undo old.png' });
      await publish();
      expect(source()).toBe(field);
      expect(field).toHaveValue(`${MINE}More.\n`);
      expect(screen.getByRole('button', { name: 'Undo old.png' })).toBeVisible();

      await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
      await waitFor(() => expect(sent).toHaveLength(2));
      expect(sent[1]).toEqual({ content: `${MINE}More.\n`, token: 'token-1' });
    });

    it('keeps the text typed when someone else saved theirs before they were ready', async () => {
      const { stored, publish } = preparedStatement();
      await saveDraft();
      fireEvent.change(source(), { target: { value: `${MINE}More.\n` } });
      stored.content = THEIRS;
      stored.token = 'token-theirs';
      await publish();
      await act(() => delay(200));
      expect(source()).toHaveValue(`${MINE}More.\n`);
    });
  });

  it('goes on from their version, keeping my text beside it to copy from', async () => {
    const { stored, saves } = sharedStatement();
    renderApp('/orgs/acme/contests/spring/tasks/sum?card=statement');
    const source = await screen.findByRole('textbox', { name: 'Statement source' });
    fireEvent.change(source, { target: { value: MINE } });
    stored.content = THEIRS;
    stored.token = 'token-theirs';

    await userEvent.click(screen.getByRole('button', { name: 'Save statement' }));
    const merge = await screen.findByRole('alert');
    await within(merge).findByRole('list', { name: 'Files that differ' });
    // Theirs is the side each file starts on; with nothing else to save,
    // nothing is sent.
    await userEvent.click(
      within(merge).getByRole('button', { name: 'Save the merged version' }),
    );

    await waitFor(() =>
      expect(screen.getByRole('textbox', { name: 'Statement source' })).toHaveValue(
        THEIRS,
      ),
    );
    expect(
      screen.getByRole('textbox', { name: 'Your text from before, to copy from' }),
    ).toHaveValue(MINE);
    expect(saves).toHaveLength(1);
  });
});
