import { useContext, useState, type ReactNode } from 'react';
import type { DefinitionProblem } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { TextInput } from '@/ui/TextInput';
import classes from './panels.module.css';
import type { Ref, Workflow } from '../model';
import { Editing, readersOf } from './panel';
import { DraftGuard } from './DraftGuard';

export function EditOnly({ children }: { children: ReactNode }) {
  return useContext(Editing) ? children : null;
}

export function LockedPanel({ children }: { children: ReactNode }) {
  return (
    <Editing.Provider value={false}>
      <fieldset disabled className={classes.locked}>
        {children}
      </fieldset>
    </Editing.Provider>
  );
}

export function CommitField({
  label,
  value,
  apply,
  description,
  placeholder,
}: {
  label: string;
  value: string;
  apply: (text: string) => string | null;
  description?: string;
  placeholder?: string;
}) {
  const [text, setText] = useState(value);
  const [shown, setShown] = useState(value);
  const [problem, setProblem] = useState<string | null>(null);
  if (shown !== value) {
    setShown(value);
    setText(value);
    setProblem(null);
  }
  return (
    <>
      <TextInput
        label={label}
        value={text}
        description={description}
        placeholder={placeholder}
        error={problem ?? undefined}
        onChange={setText}
        onCommit={() => {
          if (text !== value) setProblem(apply(text));
        }}
      />
      <DraftGuard dirty={text !== value} />
    </>
  );
}

export function Part({ children }: { children: string }) {
  return <h3 className={classes.part}>{children}</h3>;
}

export function ReadBy({ workflow, source }: { workflow: Workflow; source: Ref }) {
  const readers = readersOf(workflow, source);
  return (
    <>
      <Part>Read by</Part>
      <BodyText size="sm">
        {readers.length === 0 ? 'Nothing yet' : readers.join(', ')}
      </BodyText>
    </>
  );
}

/** The problems with one thing in a panel, under its fields. */
export function FieldProblems({ problems = [] }: { problems?: DefinitionProblem[] }) {
  return problems.map((problem) => (
    <p key={problem.message} className={classes.problemText}>
      {problem.message}
    </p>
  ));
}

/** The problems with the whole of what a panel shows. */
export function PanelProblems({
  problems,
  label,
}: {
  problems: DefinitionProblem[];
  label: string;
}) {
  if (problems.length === 0) return null;
  return (
    <ul className={classes.problems} aria-label={label}>
      {problems.map((problem) => (
        <li key={`${problem.path.join('.')} ${problem.message}`}>{problem.message}</li>
      ))}
    </ul>
  );
}

/** Takes what the panel shows out of the workflow. */
export function RemoveButton({
  children,
  onClick,
}: {
  children: ReactNode;
  onClick: () => void;
}) {
  return (
    <EditOnly>
      <div>
        <Button size="xs" variant="danger" onClick={onClick}>
          {children}
        </Button>
      </div>
    </EditOnly>
  );
}
