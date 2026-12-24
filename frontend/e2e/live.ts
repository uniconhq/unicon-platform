import { createServer, type ServerResponse } from 'node:http';
import type { AddressInfo } from 'node:net';
import type { Page } from '@playwright/test';

/**
 * The server's live events. A stubbed answer is sent whole and ended, so a
 * server of the test's own holds the stream open.
 */
export async function stubLive(page: Page) {
  const streams = new Set<ServerResponse>();
  const server = createServer((request, response) => {
    response.writeHead(200, {
      'content-type': 'text/event-stream',
      // WebKit takes the address it is sent on to for another site's.
      'access-control-allow-origin': '*',
    });
    response.write('retry: 5000\n\n');
    streams.add(response);
    request.on('close', () => streams.delete(response));
  });
  await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', resolve));
  const { port } = server.address() as AddressInfo;
  await page.route('**/api/v1/live', (route) =>
    route.continue({ url: `http://127.0.0.1:${String(port)}/` }),
  );
  page.on('close', () => {
    server.closeAllConnections();
    server.close();
  });
  return (kind: string) => {
    for (const stream of streams) stream.write(`event: ${kind}\ndata: 1\n\n`);
  };
}
