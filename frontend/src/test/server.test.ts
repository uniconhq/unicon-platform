import { http, HttpResponse } from 'msw';
import { expect, it } from 'vitest';
import { afterAnswers, server } from './server';

it('waits for the answers of the requests still wanted, not of one cancelled', async () => {
  let answered = false;
  server.use(
    http.get('/api/v1/cancelled', () => HttpResponse.json(null)),
    http.get('/api/v1/wanted', () => {
      answered = true;
      return HttpResponse.json(null);
    }),
  );

  await afterAnswers(() => {
    const cancelling = new AbortController();
    fetch('/api/v1/cancelled', { signal: cancelling.signal }).catch(() => undefined);
    cancelling.abort();
    void fetch('/api/v1/wanted');
  });

  expect(answered).toBe(true);
});
