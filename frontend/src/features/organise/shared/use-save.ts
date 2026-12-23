import { useEffect, useRef, useState } from 'react';
import { toApiError, type ApiError } from '@/api/problem';
import { askedOf } from './refusals';

/** How a save's question is answered: publish it all the same, or keep it as a draft. */
export type Answer = { confirm?: true; asked?: string; keep_as_draft?: true };

/** A file someone else changed since a change to it was made here, and its token now. */
export type MovedFile = { path: string; now: string | null };

type Progress = { stage: 'sending'; sent: number; of: number } | { stage: 'saving' };

/**
 * Where a save stands. `body` is what was sent. While `preparing`, the server
 * has written it, and publishes it once the packages it needs are ready.
 * `reading` is true while what the save changed is read again, and nothing may
 * be typed.
 */
export type SaveState<Body, Result> =
  | { stage: 'idle' }
  | Progress
  | { stage: 'preparing'; body: Body; reading: boolean }
  | { stage: 'asking'; error: ApiError; body: Body }
  | { stage: 'conflict'; error: ApiError; body: Body; moved: MovedFile[] }
  | { stage: 'refused'; error: ApiError; body: Body }
  | { stage: 'saved'; result: Result; body: Body; reading: boolean };

/** What a save's request is given beside its body. */
export type Sending = {
  answer: Answer;
  report: (progress: Progress) => void;
  /**
   * Called once the server has written the save but not published it, with how
   * to read again what it changed.
   */
  written: (read: () => Promise<void>) => Promise<void>;
  /** Aborted once this save's answer is not waited for any more. */
  signal: AbortSignal;
};

/**
 * One save of a page, from the click to its answer. `write` makes the
 * request, and `after` reads again what it changed. `movedOf` finds the
 * files behind a conflict, when files are all that moved.
 */
export function useSave<Body, Result>({
  write,
  after,
  movedOf,
}: {
  write: (body: Body, sending: Sending) => Promise<Result>;
  after?: (result: Result, body: Body) => Promise<void>;
  movedOf?: (body: Body) => Promise<MovedFile[]>;
}) {
  const [state, setState] = useState<SaveState<Body, Result>>({ stage: 'idle' });
  const waiting = useRef<AbortController>(null);
  useEffect(() => () => waiting.current?.abort(), []);

  const refusalOf = async (
    error: ApiError,
    body: Body,
  ): Promise<SaveState<Body, Result>> => {
    if (error.code === 'confirmation_required') return { stage: 'asking', error, body };
    if (error.code !== 'conflict') return { stage: 'refused', error, body };
    // What moved may not read; the conflict still says what happened.
    const moved = (await movedOf?.(body).catch(() => [])) ?? [];
    return { stage: 'conflict', error, body, moved };
  };

  const run = async (body: Body, answer: Answer): Promise<SaveState<Body, Result>> => {
    waiting.current?.abort();
    const { signal } = (waiting.current = new AbortController());
    const report = (next: SaveState<Body, Result>) => {
      if (!signal.aborted) setState(next);
      return next;
    };
    report({ stage: 'saving' });
    // What is typed while a save prepares goes on as its publication is read.
    const holds = { typing: true };
    const written = async (read: () => Promise<void>) => {
      holds.typing = false;
      report({ stage: 'preparing', body, reading: true });
      await read();
      report({ stage: 'preparing', body, reading: false });
    };
    let result: Result;
    try {
      result = await write(body, { answer, report, written, signal });
    } catch (caught) {
      return report(await refusalOf(toApiError(caught), body));
    }
    report({ stage: 'saved', result, body, reading: holds.typing });
    await after?.(result, body);
    return report({ stage: 'saved', result, body, reading: false });
  };

  const { stage } = state;
  return {
    state,
    busy:
      stage === 'sending' ||
      stage === 'saving' ||
      ('reading' in state && state.reading),
    send: (body: Body) => run(body, {}),
    /** Sends what was asked about again, with what the question was asked about. */
    confirm: () => {
      if (state.stage === 'asking')
        void run(state.body, { confirm: true, asked: askedOf(state.error) });
    },
    keepAsDraft: () => {
      if (state.stage === 'asking') void run(state.body, { keep_as_draft: true });
    },
    /** Lets the last save's answer go. */
    drop: () => {
      waiting.current?.abort();
      setState({ stage: 'idle' });
    },
  };
}

export type Save<Body, Result> = ReturnType<typeof useSave<Body, Result>>;
