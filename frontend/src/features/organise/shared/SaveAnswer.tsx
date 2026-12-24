import type { ReactNode } from 'react';
import type { ApiError } from '@/api/problem';
import type { SaveEffect } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { ErrorBlock } from '@/ui/feedback/ErrorBlock';
import { Group, Stack } from '@/ui/layout';
import { useFocusOnShow } from '@/lib/use-focus-on-show';
import { DefinitionErrors } from './DefinitionErrors';
import classes from './organise.module.css';
import { definitionErrorsOf, effectOf, stringsOf } from './refusals';
import type { Save } from './use-save';

/** The member each refusal names what stands in the way with. */
const NAMED_BY: Partial<Record<string, string>> = {
  admin_only: 'keys',
  reserved_path: 'paths',
  invalid_path: 'path',
};

/**
 * The panel an answer is shown in. It takes the focus as it appears, since
 * the Save button that had it went busy, so the answer is what a keyboard or a
 * screen reader lands on: `status` for an answer, `alert` for a refusal.
 */
export function AnswerPanel({
  role,
  children,
}: {
  role: 'status' | 'alert';
  children: ReactNode;
}) {
  const panel = useFocusOnShow<HTMLDivElement>();
  return (
    <div ref={panel} className={classes.panel} role={role} tabIndex={-1}>
      {children}
    </div>
  );
}

/** `label`, such as "About the leaderboards:". */
export function Notes({ label, notes }: { label: string; notes: string[] }) {
  if (notes.length === 0) return null;
  return (
    <>
      <BodyText>{label}</BodyText>
      <ul className={classes.named} aria-label={label.replace(/:$/, '')}>
        {notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </>
  );
}

/** The parts of what a save does, each under its label, in this order. */
const PARTS = [
  ['runs_again', 'Runs again'],
  ['scores', 'Scores'],
  ['reading', 'What contestants read'],
] as const;

/**
 * What a save does, in the same words before it, beside the question the
 * server asks, and after it, as its answer.
 */
export function Effect({ effect }: { effect: SaveEffect }) {
  return (
    <>
      <BodyText>
        <strong>{effect.summary}</strong>
      </BodyText>
      {PARTS.map(([part, label]) =>
        effect[part].length === 0 ? null : (
          <Stack key={part} gap={2}>
            <BodyText>{label}</BodyText>
            <ul className={classes.named} aria-label={label}>
              {effect[part].map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </Stack>
        ),
      )}
    </>
  );
}

/** What the server asks before it goes on, a `confirmation_required`. */
export function Question({
  error,
  confirmWord,
  onConfirm,
  onKeepAsDraft,
  onCancel,
}: {
  error: ApiError;
  /** The button's words, for what is not a save. */
  confirmWord?: string;
  onConfirm: () => void;
  /** Offers to keep a draft in place of Cancel. */
  onKeepAsDraft?: () => void;
  onCancel: () => void;
}) {
  const effect = effectOf(error);
  return (
    <>
      {effect === null ? (
        // A contest's or an extension's question has no summary; its detail asks.
        <>
          <ErrorBlock error={error} compact heading="Publish this change now?" />
          <ul className={classes.named} aria-label="What would change">
            {stringsOf(error, 'changes').map((change) => (
              <li key={change}>{change}</li>
            ))}
          </ul>
        </>
      ) : (
        <>
          <Effect effect={effect} />
          <BodyText>
            <strong>{error.detail}</strong>
          </BodyText>
        </>
      )}
      <Notes
        label="Contestants have already seen this"
        notes={stringsOf(error, 'hiding')}
      />
      <Group gap="xs">
        <Button onClick={onConfirm}>
          {confirmWord ??
            (onKeepAsDraft === undefined ? 'Save the change' : 'Publish the change')}
        </Button>
        {onKeepAsDraft === undefined ? (
          <Button variant="secondary" onClick={onCancel}>
            Cancel
          </Button>
        ) : (
          <Button variant="secondary" onClick={onKeepAsDraft}>
            Keep as draft
          </Button>
        )}
      </Group>
      {onKeepAsDraft !== undefined && (
        <BodyText tone="secondary">
          A draft keeps the change without publishing it: contestants see no difference
          until it is published.
        </BodyText>
      )}
    </>
  );
}

function Conflict({ error, onReload }: { error: ApiError; onReload: () => void }) {
  return (
    <>
      <BodyText>{error.detail}</BodyText>
      <BodyText tone="secondary">
        Nothing was saved, and your changes are still here. Reloading shows their
        version and replaces your changes, so copy anything you want to keep first.
      </BodyText>
      <Group gap="xs">
        <Button variant="secondary" onClick={onReload}>
          Reload
        </Button>
      </Group>
    </>
  );
}

function Refusal({ error, children }: { error: ApiError; children: ReactNode }) {
  const member = NAMED_BY[error.code];
  const named = member === undefined ? [] : stringsOf(error, member);
  return (
    <>
      <ErrorBlock error={error} compact heading="Couldn’t save" />
      {named.length > 0 && (
        <ul className={classes.named} aria-label="What stands in the way">
          {named.map((item) => (
            <li key={item} className={classes.mono}>
              {item}
            </li>
          ))}
        </ul>
      )}
      {children}
    </>
  );
}

/**
 * What a page's last save came back with, the same on every page: what was
 * saved, in the page's own words; the server's question; someone else's
 * change in the way; or why it was refused, with where to fix each problem.
 */
export function SaveAnswer<Body, Result>({
  save,
  saved,
  problems = (error) => <DefinitionErrors errors={definitionErrorsOf(error)} />,
  drafts = false,
  onReload,
}: {
  save: Save<Body, Result>;
  /** A page that shows what it saved in another way says nothing here. */
  saved?: (result: Result) => ReactNode;
  problems?: (error: ApiError, body: Body) => ReactNode;
  /** Whether the save may be kept as a draft rather than published. */
  drafts?: boolean;
  onReload: () => void;
}) {
  const { state } = save;
  // Each answer is the same panel to React, so one that follows packages being
  // prepared takes no focus from what is typed meanwhile.
  switch (state.stage) {
    case 'idle':
    case 'sending':
    case 'saving':
      return null;
    case 'preparing':
      return (
        <AnswerPanel role="status">
          <BodyText>Preparing packages…</BodyText>
        </AnswerPanel>
      );
    case 'saved':
      if (saved === undefined) return null;
      return <AnswerPanel role="status">{saved(state.result)}</AnswerPanel>;
    case 'asking':
      return (
        <AnswerPanel role="alert">
          <Question
            error={state.error}
            onConfirm={save.confirm}
            onKeepAsDraft={drafts ? save.keepAsDraft : undefined}
            onCancel={save.drop}
          />
        </AnswerPanel>
      );
    case 'conflict':
      return (
        <AnswerPanel role="alert">
          <Conflict error={state.error} onReload={onReload} />
        </AnswerPanel>
      );
    case 'refused':
      return (
        <AnswerPanel role="alert">
          <Refusal error={state.error}>{problems(state.error, state.body)}</Refusal>
        </AnswerPanel>
      );
  }
}
