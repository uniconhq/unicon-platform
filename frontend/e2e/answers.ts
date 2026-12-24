import type { Route } from '@playwright/test';

export function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: status < 400 ? 'application/json' : 'application/problem+json',
    body: JSON.stringify(body),
  });
}

/** A refusal in the server's shape. */
export function refuse(
  route: Route,
  status: number,
  code: string,
  detail: string,
  extra: Record<string, unknown> = {},
) {
  return json(
    route,
    { type: 'about:blank', title: code, status, code, detail, ...extra },
    status,
  );
}

/** Asks first, saying `words`, and answers with what `then` made once confirmed. */
export function asksFirst(route: Route, words: string, then: () => unknown) {
  const { confirm } = route.request().postDataJSON() as { confirm: boolean };
  return confirm
    ? json(route, then())
    : refuse(route, 409, 'confirmation_required', words);
}
