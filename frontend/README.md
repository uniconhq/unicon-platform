# The frontend

The React app that organisers and contestants use to run and enter Unicon
contests. It holds no rules: it sends what people enter and shows what the
backend answers.

It talks only to the backend, through relative `/api/v1/...` calls. Its API
types are generated from the backend's `openapi.json`. It ships as static
files in an nginx image. The proxy in `deploy/` puts it and the backend on one
address.

## Layout

```
src/
  api/       generated types, fetch client, query and change helpers, error text
  lib/       the backend's clock, addresses, route params, shared helpers
  session/   who is signed in, sign-out, Forgejo's address
  live/      the live update stream
  theme/     design tokens, fonts, CSS variables
  ui/        shell and wrappers over Mantine, shared views
  features/  pages: home, auth, account, contest (contestants), organise
  test/      Vitest setup, MSW server, fixtures, render helpers
e2e/         Playwright browser tests
```

## Running it locally

You need Node 24 (see `.node-version`) and pnpm.

```sh
pnpm install
pnpm dev            # http://localhost:5173
```

The dev server forwards `/api` and the upload and download paths to
`http://localhost:8080`, where the site in `deploy/` answers. Use another
backend with `VITE_API_PROXY=http://localhost:8000 pnpm dev`; uploads and
downloads then fail, since only the proxy in `deploy/` carries files. The
settings are listed in [`.env.example`](.env.example). Signing in from `:5173`
ends on `:8080`; going back to `:5173` keeps you signed in.

Checks (CI runs these, the browser tests in all three browsers):

```sh
pnpm lint           # ESLint, then knip
pnpm format:check   # Prettier
pnpm typecheck
pnpm test           # Vitest, with MSW in place of the backend
pnpm build          # into dist/
pnpm exec playwright install chromium firefox webkit   # once
pnpm e2e            # Playwright in Chromium, own dev server on :5190, no backend needed
pnpm e2e:all        # the same in all three
```

The image:

```sh
docker build -t unicon-frontend .
docker run --rm -p 8081:8080 unicon-frontend
```

## API types

`src/api/schema.d.ts` is generated and committed. Do not edit it by hand.
It comes from `backend/openapi.json`. When that changes, run this and fix any
type errors. CI fails when the file is old.

```sh
pnpm gen:api
pnpm gen:api --from http://localhost:8000/openapi.json   # a backend run on its own
```

## Don't break

- Import Mantine only through `src/ui` (ESLint enforces it).
- A feature never imports from another feature. Move shared code to `ui/`,
  `lib/`, `api/` or `theme/`.
- Use the backend's time from `lib/time.ts`, never the laptop clock.
- Signing in is a full-page link to `/api/v1/auth/login`, never a fetch. The
  app never sees a password or token.
- Error text comes from `api/describe-error.ts`, keyed by the error `code`.
- Words on screen follow [`GLOSSARY.md`](GLOSSARY.md).
