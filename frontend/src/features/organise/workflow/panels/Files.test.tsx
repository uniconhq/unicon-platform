import { partTransfer } from '@/test/part-uploads';
import { describe, expect, it } from 'vitest';
import { screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { problem } from '@/test/server';
import { CLASSIC, valuesOf, WORKFLOW_API } from '@/test/workflows';
import { barButton, findDialog, openEditor, openFiles } from '@/test/workflow-editor';
import { fileContent, treeEntry } from '@/test/organiser';

describe('the workflow files', () => {
  it('uploads a file, saves it with the draft and publishes that repository revision', async () => {
    const sent: unknown[] = [];
    let published: unknown;
    let savedFile = false;
    const checked: string[][] = [];
    const { user, backend } = openEditor({
      handlers: [
        http.post('/api/v1/workflows/check', async ({ request }) => {
          const { paths } = (await request.json()) as { paths?: string[] };
          checked.push(paths ?? []);
          return HttpResponse.json({
            problems: paths?.includes('scorer/main.py')
              ? []
              : [
                  {
                    path: ['steps', 0, 'with', 'source'],
                    message: 'There is no file scorer/main.py in this workflow.',
                  },
                ],
          });
        }),
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json(
            savedFile ? [{ path: 'scorer/main.py', type: 'file', size: 10 }] : [],
          ),
        ),
        http.get(`${WORKFLOW_API}/files/*`, () => problem(404, 'not_found')),
        http.post(`${WORKFLOW_API}/part-uploads`, async ({ request }) => {
          sent.push(await request.json());
          return HttpResponse.json(partTransfer('upload-1'));
        }),
        http.put('/-/uploads/upload-1', () => new HttpResponse(null)),
        http.post(`${WORKFLOW_API}/part-uploads/upload-1/finish`, () =>
          HttpResponse.json(partTransfer('finished', 'stored')),
        ),
        http.put(`${WORKFLOW_API}/draft`, async ({ request }) => {
          sent.push(await request.json());
          savedFile = true;
          return HttpResponse.json({
            request: valuesOf(CLASSIC),
            token: 'saved',
            revision: 'files-commit',
          });
        }),
        http.post(`${WORKFLOW_API}/versions`, async ({ request }) => {
          published = await request.json();
          return HttpResponse.json({ version: 'v1' });
        }),
      ],
    });
    await screen.findAllByText('There is no file scorer/main.py in this workflow.');
    const files = await openFiles(user);
    expect(files).toHaveTextContent(
      'Anyone signed in can read a published version’s files. Keep hidden answers and other secret files in the task.',
    );
    // The folder is beside the drop, and the drop uploads at once.
    await user.type(
      within(files).getByRole('textbox', { name: 'Into folder (optional)' }),
      'scorer',
    );
    await user.upload(
      within(files).getByLabelText('Add files'),
      new File(['print(42)\n'], 'main.py'),
    );
    await within(files).findByText('scorer/main.py: uploaded, waiting for Save');
    await waitFor(() => expect(checked.at(-1)).toContain('scorer/main.py'));
    await waitFor(() =>
      expect(
        screen.queryByText('There is no file scorer/main.py in this workflow.'),
      ).toBeNull(),
    );
    expect(backend.state.saves).toEqual([]);
    // An upload waiting for Save is not in a version until it is saved.
    await user.click(barButton('Publish version'));
    expect(await findDialog('Publish v1')).toHaveTextContent(
      'Anyone signed in can read its files, so keep hidden answers and other secret files in the task.',
    );
    expect(
      within(await findDialog('Publish v1')).getByRole('button', {
        name: 'Save and publish v1',
      }),
    ).toBeInTheDocument();
    await user.click(
      within(await findDialog('Publish v1')).getByRole('button', { name: 'Cancel' }),
    );
    await user.click(barButton('Save'));
    await waitFor(() => expect(barButton('Save')).toBeDisabled());
    expect(sent).toEqual([
      expect.objectContaining({
        path: 'scorer/main.py',
        size: 10,
        sha256: expect.stringMatching(/^[a-f0-9]{64}$/) as string,
      }),
      {
        request: valuesOf(CLASSIC),
        token: 'token-1',
        changes: [
          {
            path: 'scorer/main.py',
            token: null,
            upload: 'upload-1',
            encoding: 'utf-8',
            remove: false,
          },
        ],
      },
    ]);
    await user.click(barButton('Publish version'));
    await user.click(
      within(await findDialog('Publish v1')).getByRole('button', {
        name: 'Publish v1',
      }),
    );
    await waitFor(() =>
      expect(published).toEqual({
        version: 'v1',
        token: 'saved',
        revision: 'files-commit',
      }),
    );
  });
  it('uses a finished upload over the file as the page listed it, never one saved since', async () => {
    const { user, backend } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([treeEntry({ path: 'tool.py', size: 1, token: 'listed' })]),
        ),
        // Someone else has saved it since the page listed it.
        http.get(`${WORKFLOW_API}/files/:path`, () =>
          HttpResponse.json(
            fileContent({ path: 'tool.py', content: 'theirs', token: 'theirs' }),
          ),
        ),
        http.get(`${WORKFLOW_API}/part-uploads`, () =>
          HttpResponse.json([{ ...partTransfer('mine', 'stored'), path: 'tool.py' }]),
        ),
      ],
    });
    const files = await openFiles(user);
    await within(files).findByText('Saved files');
    await user.click(
      await within(files).findByRole('button', { name: 'Use uploaded tool.py' }),
    );
    await within(files).findByRole('list', { name: 'File changes' });
    await user.click(barButton('Save'));
    await waitFor(() =>
      expect(backend.state.saves.at(-1)).toMatchObject({
        changes: [{ path: 'tool.py', token: 'listed', upload: 'mine' }],
      }),
    );
  });

  it('says why a save of a file Unicon writes is refused', async () => {
    const said =
      'Unicon writes values.yaml from the workflow’s steps, so it can’t be edited.';
    const { user } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/files/*`, () => problem(404, 'not_found')),
        http.post(`${WORKFLOW_API}/part-uploads`, () =>
          HttpResponse.json(partTransfer('upload-1')),
        ),
        http.put('/-/uploads/upload-1', () => new HttpResponse(null)),
        http.post(`${WORKFLOW_API}/part-uploads/upload-1/finish`, () =>
          HttpResponse.json(partTransfer('finished', 'stored')),
        ),
        http.put(`${WORKFLOW_API}/draft`, () =>
          problem(422, 'invalid_inputs', {
            detail: said,
            errors: [{ input: 'values.yaml', message: said }],
          }),
        ),
      ],
    });
    const files = await openFiles(user);
    await user.upload(
      within(files).getByLabelText('Add files'),
      new File(['a: 1\n'], 'values.yaml'),
    );
    await within(files).findByText('values.yaml: uploaded, waiting for Save');
    await user.click(barButton('Save'));

    const refused = await screen.findByRole('alert');
    expect(refused).toHaveTextContent('Couldn’t save');
    expect(refused).toHaveTextContent(said);
  });

  it('lists the files Unicon writes to read only, and checks no step against them', async () => {
    const checked: string[][] = [];
    const { user } = openEditor({
      handlers: [
        http.post('/api/v1/workflows/check', async ({ request }) => {
          const { paths } = (await request.json()) as { paths?: string[] };
          checked.push(paths ?? []);
          return HttpResponse.json({ problems: [] });
        }),
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([
            treeEntry({ path: '.forgejo', kind: 'directory', unicon: true }),
            treeEntry({
              path: 'values.yaml',
              token: 'values-token',
              size: 3,
              version: 'old',
              unicon: true,
            }),
            treeEntry({
              path: 'score.py',
              token: 'score-token',
              size: 3,
              version: 'old',
            }),
          ]),
        ),
        http.get(`${WORKFLOW_API}/files/values.yaml`, () =>
          HttpResponse.json(
            fileContent({
              path: 'values.yaml',
              content: 'a: 1\n',
              token: 'values-token',
              version: 'old',
            }),
          ),
        ),
      ],
    });
    await waitFor(() => expect(checked.at(-1)).toEqual(['score.py']));
    const files = await openFiles(user);
    expect(
      await within(files).findByRole('button', { name: /^score\.py/ }),
    ).toBeInTheDocument();
    await user.click(within(files).getByRole('button', { name: /^values\.yaml/ }));
    expect(within(files).queryByLabelText('Replace values.yaml')).toBeNull();
    expect(
      within(files).queryByRole('button', { name: 'Remove values.yaml' }),
    ).toBeNull();
  });

  it('removes a saved file with its token, and lets the removal be undone', async () => {
    const { user, backend } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([
            treeEntry({ path: 'score.py', token: 'old-file', size: 3, version: 'old' }),
          ]),
        ),
        http.get(`${WORKFLOW_API}/files/score.py`, () =>
          HttpResponse.json(
            fileContent({
              path: 'score.py',
              content: 'old',
              token: 'old-file',
              version: 'old',
            }),
          ),
        ),
      ],
    });
    const files = await openFiles(user);
    await user.click(await within(files).findByRole('button', { name: /^score.py/ }));
    await user.click(within(files).getByRole('button', { name: 'Remove score.py' }));
    expect(within(files).getByText('score.py: removed on Save')).toBeInTheDocument();
    await user.click(within(files).getByRole('button', { name: 'Undo score.py' }));
    expect(barButton('Save')).toBeDisabled();
    await user.click(within(files).getByRole('button', { name: 'Remove score.py' }));
    await user.click(barButton('Save'));
    await waitFor(() => expect(backend.state.saves).toHaveLength(1));
    expect(backend.state.saves[0]).toEqual({
      request: valuesOf(CLASSIC),
      token: 'token-1',
      changes: [
        { path: 'score.py', token: 'old-file', encoding: 'utf-8', remove: true },
      ],
    });
  });

  it('downloads a saved file of the draft through the door, an upload as well as text', async () => {
    const { user } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([
            treeEntry({
              path: 'score.py',
              token: 'score-token',
              size: 9,
              href: '/-/downloads/workflows/kenny/tuned/draft/score.py',
              version: 'old',
            }),
            treeEntry({
              path: 'big input.bin',
              token: 'big-token',
              size: 130,
              href: '/-/downloads/workflows/kenny/tuned/draft/big%20input.bin',
              upload: { size: 5_000_000, digest: 'a'.repeat(64) },
              version: 'old',
            }),
          ]),
        ),
        http.get(`${WORKFLOW_API}/files/*`, ({ request }) =>
          new URL(request.url).pathname.endsWith('score.py')
            ? HttpResponse.json(
                fileContent({
                  path: 'score.py',
                  content: 'print(1)\n',
                  token: 'score-token',
                  href: '/-/downloads/workflows/kenny/tuned/draft/score.py',
                  version: 'old',
                }),
              )
            : HttpResponse.json(
                fileContent({
                  path: 'big input.bin',
                  content: 'pointer',
                  token: 'big-token',
                  href: '/-/downloads/workflows/kenny/tuned/draft/big%20input.bin',
                  upload: { size: 5_000_000, digest: 'a'.repeat(64) },
                  version: 'old',
                }),
              ),
        ),
      ],
    });
    const files = await openFiles(user);
    await user.click(await within(files).findByRole('button', { name: /^big input/ }));
    expect(
      await within(files).findByRole('link', { name: 'Download big input.bin' }),
    ).toHaveAttribute(
      'href',
      '/-/downloads/workflows/kenny/tuned/draft/big%20input.bin',
    );
    await user.click(within(files).getByRole('button', { name: /^score\.py/ }));
    expect(
      await within(files).findByRole('link', { name: 'Download score.py' }),
    ).toHaveAttribute('href', '/-/downloads/workflows/kenny/tuned/draft/score.py');
  });

  it('asks before removing a file a step reads, naming the steps', async () => {
    const { user } = openEditor({
      draft: CLASSIC.replace('${{ inputs.answer }}', '${{ workflow.expected.out }}'),
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([
            treeEntry({
              path: 'expected.out',
              token: 'expected-token',
              size: 3,
              version: 'old',
            }),
          ]),
        ),
        http.get(`${WORKFLOW_API}/files/expected.out`, () =>
          HttpResponse.json(
            fileContent({
              path: 'expected.out',
              content: '42\n',
              token: 'expected-token',
              version: 'old',
            }),
          ),
        ),
      ],
    });
    const files = await openFiles(user);
    await user.click(
      await within(files).findByRole('button', { name: /^expected\.out/ }),
    );
    await user.click(
      within(files).getByRole('button', { name: 'Remove expected.out' }),
    );
    expect(within(files).getByRole('alert')).toHaveTextContent(
      'check reads expected.out, and would read nothing once it is removed.',
    );
    await user.click(within(files).getByRole('button', { name: 'Keep it' }));
    expect(within(files).queryByRole('list', { name: 'File changes' })).toBeNull();

    await user.click(
      within(files).getByRole('button', { name: 'Remove expected.out' }),
    );
    await user.click(within(files).getByRole('button', { name: 'Remove it anyway' }));
    expect(
      within(files).getByText('expected.out: removed on Save'),
    ).toBeInTheDocument();
  });

  it('replaces a saved file with its read token and keeps the upload after a conflict', async () => {
    let sent: unknown;
    const { user } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/tree`, () =>
          HttpResponse.json([
            treeEntry({ path: 'score.py', token: 'old-file', size: 3, version: 'old' }),
          ]),
        ),
        http.get(`${WORKFLOW_API}/files/score.py`, () =>
          HttpResponse.json(
            fileContent({
              path: 'score.py',
              content: 'old',
              token: 'old-file',
              version: 'old',
            }),
          ),
        ),
        http.post(`${WORKFLOW_API}/part-uploads`, () =>
          HttpResponse.json(partTransfer('replacement')),
        ),
        http.post(`${WORKFLOW_API}/part-uploads/replacement/finish`, () =>
          HttpResponse.json(partTransfer('finished', 'stored')),
        ),
        http.put(`${WORKFLOW_API}/draft`, async ({ request }) => {
          sent = await request.json();
          return problem(409, 'conflict', {
            detail: 'The workflow has changed. Reload it.',
          });
        }),
      ],
    });
    const files = await openFiles(user);
    await user.click(await within(files).findByRole('button', { name: /^score.py/ }));
    await user.upload(
      within(files).getByLabelText('Replace score.py'),
      new File(['new'], 'new.py'),
    );
    await within(files).findByText('score.py: uploaded, waiting for Save');
    await user.click(barButton('Save'));
    await screen.findByText('The workflow has changed. Reload it.');
    expect(sent).toEqual({
      request: valuesOf(CLASSIC),
      token: 'token-1',
      changes: [
        {
          path: 'score.py',
          token: 'old-file',
          encoding: 'utf-8',
          remove: false,
          upload: 'replacement',
        },
      ],
    });
    expect(
      within(files).getByText('score.py: uploaded, waiting for Save'),
    ).toBeInTheDocument();
    expect(barButton('Save')).toBeEnabled();
  });
  it('keeps a new file token when replacing its pending upload', async () => {
    let reads = 0;
    let completed = 0;
    const { user, backend } = openEditor({
      handlers: [
        http.get(`${WORKFLOW_API}/files/new.py`, () => {
          reads += 1;
          return reads === 1
            ? problem(404, 'not_found')
            : HttpResponse.json({ token: 'someone-elses-file' });
        }),
        http.post(`${WORKFLOW_API}/part-uploads`, () =>
          HttpResponse.json(partTransfer('new-upload')),
        ),
        http.post(`${WORKFLOW_API}/part-uploads/new-upload/finish`, () => {
          completed += 1;
          return HttpResponse.json(partTransfer('finished', 'stored'));
        }),
      ],
    });
    const files = await openFiles(user);
    for (const [at, content] of ['first', 'second'].entries()) {
      await user.upload(
        within(files).getByLabelText('Add files'),
        new File([content], 'new.py'),
      );
      await waitFor(() => expect(completed).toBe(at + 1));
      await waitFor(() => expect(barButton('Save')).toBeEnabled());
      expect(
        within(files).getByText('new.py: uploaded, waiting for Save'),
      ).toBeInTheDocument();
    }
    await user.click(barButton('Save'));
    await waitFor(() => expect(backend.state.saves).toHaveLength(1));
    expect(reads).toBe(1);
    expect(backend.state.saves[0]).toEqual({
      request: valuesOf(CLASSIC),
      token: 'token-1',
      changes: [
        {
          path: 'new.py',
          token: null,
          encoding: 'utf-8',
          remove: false,
          upload: 'new-upload',
        },
      ],
    });
  });
});
