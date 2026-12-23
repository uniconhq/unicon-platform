import { useEffect, useRef, type ReactNode } from 'react';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { Progress } from '@/ui/Progress';
import { Group } from '@/ui/layout';
import type { TaskSave } from '../use-task-save';
import { CHECKING } from '../../formula/check';
import classes from '../task.module.css';

/** The answers that ask for a choice. */
const TO_CHOOSE = new Set<TaskSave['state']['stage']>(['asking', 'conflict']);

/**
 * The one save of the task's cards, in view at the foot of the window while
 * there is something to save: what changed, a line each, what the save will
 * do that the organiser should know first, and Save, which publishes the
 * task, or keeps it as a draft when it has problems. While larger files are
 * sent, how many have gone. Once nothing is left to save, the last save's
 * answer leaves the foot of the window and stands in the page at the bar's
 * place, with Close; an answer that asks for a choice stays in view until
 * it is made. While a save asks before it publishes, its two
 * answers are the way on, and the bar has no Save of its own beside them.
 */
export function SaveBar({
  lines,
  problems,
  checking,
  saving,
  onSave,
  onDiscard,
  children,
}: {
  lines: string[];
  /** What keeps the cards from saving, such as two values with one name. */
  problems: string[];
  /** Whether the save waits for the server's check of an edited formula, whose tree it writes. */
  checking: boolean;
  saving: TaskSave;
  onSave: () => void;
  onDiscard: () => void;
  /** The last save's answer, under the bar. */
  children: ReactNode;
}) {
  const { state, busy, drop } = saving;
  const section = useRef<HTMLElement>(null);
  const answer = !busy && state.stage !== 'idle';
  const held = problems.length > 0 || checking;
  const settled = lines.length === 0 && answer && !TO_CHOOSE.has(state.stage);
  // The answer is where the keyboard is; keep it in view as it settles.
  useEffect(() => {
    if (settled) section.current?.scrollIntoView({ block: 'nearest' });
  }, [settled]);
  if (lines.length === 0 && !busy && !answer) return null;
  return (
    <section
      ref={section}
      className={
        settled ? `${classes.saveBar} ${classes.saveSettled}` : classes.saveBar
      }
      aria-label="Save the task"
    >
      {lines.length > 0 && <Changes lines={lines} />}
      {problems.length > 0 && (
        <BodyText tone="secondary">Fix before saving: {problems.join(' ')}</BodyText>
      )}
      {checking && <BodyText tone="secondary">{CHECKING}</BodyText>}
      {state.stage === 'sending' && <FilesSent {...state} />}
      {lines.length > 0 && (
        <Choices saving={saving} held={held} onSave={onSave} onDiscard={onDiscard} />
      )}
      {children}
      {settled && (
        <Group gap="6px 10px">
          <Button variant="secondary" onClick={drop} label="Close the save’s answer">
            Close
          </Button>
        </Group>
      )}
    </section>
  );
}

function Choices({
  saving: { state, busy },
  held,
  onSave,
  onDiscard,
}: {
  saving: TaskSave;
  held: boolean;
  onSave: () => void;
  onDiscard: () => void;
}) {
  const asking = state.stage === 'asking';
  return (
    <Group gap="6px 10px">
      {!asking && (
        <Button loading={busy} disabled={held} onClick={onSave}>
          Save
        </Button>
      )}
      <Button variant="secondary" disabled={busy} onClick={onDiscard}>
        Discard changes
      </Button>
      {!asking && (
        <BodyText tone="secondary">
          Saving publishes the task, asking first while its contest runs; a save with
          problems is kept as a draft.
        </BodyText>
      )}
    </Group>
  );
}

function Changes({ lines }: { lines: string[] }) {
  return (
    <>
      <BodyText>
        {lines.length === 1
          ? 'One change to save:'
          : `${String(lines.length)} changes to save:`}
      </BodyText>
      <ul className={classes.changes} aria-label="What changed">
        {lines.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
    </>
  );
}

function FilesSent({ sent, of }: { sent: number; of: number }) {
  if (of === 0) return null;
  return (
    <>
      <BodyText tone="secondary">
        Sending files: {sent} of {of}
      </BodyText>
      <Progress value={Math.round((sent / of) * 100)} label="Files sent" />
    </>
  );
}
