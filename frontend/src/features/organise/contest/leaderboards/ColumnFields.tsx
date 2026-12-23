import type { Catalogue, DefinitionError } from '@/api/schema';
import { Card } from '@/ui/Card';
import { IconButton } from '@/ui/IconButton';
import { TextInput } from '@/ui/TextInput';
import { FormulaCard } from '../../formula/FormulaCard';
import { Chip } from '@/ui/Chip';
import type { FormulaScope } from '../../formula/pieces';
import type { FlowAbout } from '../../formula/flow';
import type { FormulaAnswer, LineCheck } from '../../formula/check';
import { Group } from '@/ui/layout';
import classes from './leaderboards.module.css';
import { columnField, type ColumnDraft } from './model';
import { messagesFor, notesFor } from './field-refusals';

/**
 * What the column gives, in a word; null while the server has not checked its
 * line as it stands.
 */
function columnKind(
  column: ColumnDraft,
  answer: FormulaAnswer | undefined,
  refused: boolean,
): string | null {
  if (column.text.trim() === '') return 'empty';
  const current = answer?.text === column.text ? answer : undefined;
  if (refused || (current !== undefined && current.problems.length > 0))
    return 'to fix';
  return current?.kind ?? null;
}

export function ColumnFields({
  column,
  leaderboardKey,
  answer,
  check,
  catalogue,
  scope,
  refused,
  disabled,
  names,
  autoFocus,
  onName,
  onNamed,
  onLine,
  onRemove,
}: {
  column: ColumnDraft;
  leaderboardKey: string;
  answer: FormulaAnswer | undefined;
  check: LineCheck | undefined;
  catalogue: Catalogue | null;
  scope: FormulaScope | null;
  refused: readonly DefinitionError[];
  disabled: boolean;
  names: ReadonlyMap<string, Omit<FlowAbout, 'name'>>;
  autoFocus: boolean;
  onName: (name: string) => void;
  onNamed: () => void;
  onLine: (line: string) => void;
  onRemove: () => void;
}) {
  const field = columnField(leaderboardKey, column);
  const messages = messagesFor(field, refused);
  const kind = columnKind(column, answer, messages.length > 0);
  const name = column.name === '' ? 'the new column' : column.name;
  const head = (
    <Group gap="md" align="flex-start" justify="space-between">
      <TextInput
        label="Name"
        value={column.name}
        width="lg"
        disabled={disabled}
        error={catalogue === null || scope === null ? messages[0] : undefined}
        onChange={onName}
        onCommit={onNamed}
      />
      {kind !== null && <Chip tone={kind === 'to fix' ? 'warn' : 'quiet'}>{kind}</Chip>}
      <span className={classes.gap} />
      {!disabled && (
        <IconButton
          sign="✕"
          label={`Remove ${column.name === '' ? 'column' : column.name}`}
          disabled={disabled}
          onClick={onRemove}
        />
      )}
    </Group>
  );
  return (
    <div role="group" data-field={field} aria-label={name}>
      {catalogue === null || scope === null ? (
        <Card>{head}</Card>
      ) : (
        <FormulaCard
          disabled={disabled}
          head={head}
          name={name}
          names={names}
          label={name}
          scope={scope}
          catalogue={catalogue}
          value={column.text}
          kind={kind ?? ''}
          answer={answer}
          check={check}
          notes={notesFor(field, refused)}
          trouble={messages[0]}
          autoFocus={autoFocus}
          onChange={onLine}
        />
      )}
    </div>
  );
}
