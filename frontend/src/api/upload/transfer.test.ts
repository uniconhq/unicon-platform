import { describe, expect, it, vi } from 'vitest';
import { http, HttpResponse } from 'msw';
import { isApiError } from '@/api/problem';
import { server } from '@/test/server';
import { passTime, withFakeTimers } from '@/test/timers';
import { digestOf } from './digest';
import { sendPartToStore, sendToForgejo, wasCut } from './transfer';

const DOOR = '/-/uploads/abc';

describe('sending a file through the door', () => {
  it('puts the file itself, once, and reports it as sent', async () => {
    // The test fetch carries no Blob bytes; the end-to-end run checks those.
    const methods: string[] = [];
    server.use(
      http.put(DOOR, ({ request }) => {
        methods.push(request.method);
        return new HttpResponse(null, { status: 200 });
      }),
    );
    const shares: number[] = [];

    await sendToForgejo(DOOR, new File(['123456'], 'model.bin'), (share) =>
      shares.push(share),
    );

    expect(methods).toEqual(['PUT']);
    expect(shares.at(-1)).toBe(1);
  });

  it('fails whatever Forgejo says, since none of it is the sender’s to act on', async () => {
    for (const status of [403, 422, 500]) {
      server.use(http.put(DOOR, () => new HttpResponse('<Error/>', { status })));

      const sent = sendToForgejo(DOOR, new File(['12'], 'model.bin'), () => {});

      await expect(sent).rejects.toSatisfy(
        (error) =>
          isApiError(error) && error.code === 'upload_failed' && !wasCut(error),
      );
    }
  });

  it('fails as cut when the connection breaks, so it can be sent again', async () => {
    server.use(http.put(DOOR, () => HttpResponse.error()));

    const sent = sendToForgejo(DOOR, new File(['12'], 'model.bin'), () => {});

    await expect(sent).rejects.toSatisfy(wasCut);
  });
});

describe('a stalled upload', () => {
  withFakeTimers();

  it('is given up as cut after half a minute of sending nothing', async () => {
    server.use(http.put(DOOR, () => new Promise<never>(() => {})));

    const sent = sendToForgejo(DOOR, new File(['1'], 'main.py'), () => {});
    const outcome = sent.catch((error: unknown) => error);
    await passTime(30_000);

    const error = await outcome;
    expect(isApiError(error) && error.code).toBe('upload_failed');
    expect(wasCut(error)).toBe(true);
  });

  it.each([
    { name: 'contestant', send: sendToForgejo, limit: 300_000 },
    { name: 'multipart', send: sendPartToStore, limit: 30_000 },
  ])(
    'waits $limit ms for the $name answer after the last byte',
    async ({ send, limit }) => {
      // msw reports no upload progress, so this stand-in does.
      class Sent {
        readonly upload: {
          onprogress?: (event: { loaded: number }) => void;
          onload?: () => void;
        } = {};
        open() {}
        setRequestHeader() {}
        abort() {}
        send(file: File) {
          queueMicrotask(() => {
            this.upload.onprogress?.({ loaded: file.size });
            this.upload.onload?.();
          });
        }
      }
      vi.stubGlobal('XMLHttpRequest', Sent);
      try {
        let settled = false;
        const outcome = send(DOOR, new File(['1'], 'main.py'), () => {})
          .catch((error: unknown) => error)
          .finally(() => (settled = true));
        await passTime(limit - 1_000);
        expect(settled).toBe(false);
        await passTime(1_000);

        expect(wasCut(await outcome)).toBe(true);
      } finally {
        vi.unstubAllGlobals();
      }
    },
  );
});

describe('working out what a file hashes to', () => {
  it('reads it in slices and never holds it whole', async () => {
    const content = 'print(1)\n';
    const shares: number[] = [];

    const digest = await digestOf(new File([content], 'main.py'), (share) =>
      shares.push(share),
    );

    expect(digest).toBe(
      'cc42155088fca5730758db72b2a5bca33112a941dfaa2d43098ec422ce4ea213',
    );
    expect(shares.at(-1)).toBe(1);
  });

  it('gives an empty file its own digest rather than nothing', async () => {
    const digest = await digestOf(new File([], 'empty.bin'), () => {});

    expect(digest).toBe(
      'e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855',
    );
  });
});
