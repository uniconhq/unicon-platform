import { $api } from '@/api/query';
import type { DefinitionError } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { IconButton } from '@/ui/IconButton';
import { Textarea } from '@/ui/Textarea';
import { TextInput } from '@/ui/TextInput';
import { Stack } from '@/ui/layout';
import { FieldBox } from '../contest/ContestFile';
import { isUnder } from '../problem-path';
import classes from './forms.module.css';
import type { ToolchainValues } from './toolchain-values';
import { freshKey } from './values';

/**
 * An `environment`, a task's or a workflow's: each language's toolchain
 * version, its edition where it has one, and the packages it installs. What
 * is offered and allowed is the forge's to say. `onCommit`, when given, is
 * called as a field is left or a row removed.
 */
export function Toolchains({
  toolchains,
  errors,
  disabled = false,
  onChange,
  onCommit,
}: {
  toolchains: readonly ToolchainValues[];
  /** What the forge said, on the language it is about or atop the rows. */
  errors: readonly DefinitionError[];
  disabled?: boolean;
  onChange: (toolchains: ToolchainValues[]) => void;
  onCommit?: (toolchains: ToolchainValues[]) => void;
}) {
  const blocks = $api.useQuery('get', '/api/v1/blocks');
  const nameOf = (language: string) =>
    blocks.data?.languages.find((each) => each.id === language.trim())?.name;
  const set = (key: string, change: Partial<ToolchainValues>) =>
    onChange(toolchains.map((row) => (row.key === key ? { ...row, ...change } : row)));
  const commit = onCommit === undefined ? undefined : () => onCommit([...toolchains]);
  return (
    <Stack gap="md">
      {errors
        .filter((error) => error.path.length === 1 && error.path[0] === 'environment')
        .map((error) => (
          <BodyText key={error.message}>{error.message}</BodyText>
        ))}
      {toolchains.map((row) => {
        const said = errors
          .filter((error) => isUnder(error.path, ['environment', row.language.trim()]))
          .map((error) => error.message)
          .join(' ');
        return (
          <FieldBox key={row.key} name={`toolchain-${row.language.trim()}`}>
            <div className={classes.grid}>
              <TextInput
                label="Language"
                description={nameOf(row.language)}
                value={row.language}
                placeholder="python"
                onChange={(language) => set(row.key, { language })}
                onCommit={commit}
                disabled={disabled}
              />
              <TextInput
                label="Version"
                value={row.version}
                onChange={(version) => set(row.key, { version })}
                onCommit={commit}
                disabled={disabled}
              />
              <TextInput
                label="Edition"
                value={row.edition}
                onChange={(edition) => set(row.key, { edition })}
                onCommit={commit}
                disabled={disabled}
              />
              <Textarea
                label="Conda packages"
                description="One a line."
                value={row.conda}
                rows={2}
                onChange={(conda) => set(row.key, { conda })}
                onCommit={commit}
                readOnly={disabled}
              />
              <Textarea
                label="Packages"
                description="One a line."
                value={row.packages}
                rows={2}
                onChange={(packages) => set(row.key, { packages })}
                onCommit={commit}
                readOnly={disabled}
              />
            </div>
            {said !== '' && <BodyText>{said}</BodyText>}
            <IconButton
              sign="✕"
              label={`Remove ${row.language.trim() || 'this toolchain'}`}
              disabled={disabled}
              onClick={() => {
                const next = toolchains.filter((each) => each.key !== row.key);
                onChange(next);
                onCommit?.(next);
              }}
            />
          </FieldBox>
        );
      })}
      <div>
        <Button
          variant="secondary"
          disabled={disabled}
          onClick={() =>
            onChange([
              ...toolchains,
              {
                key: freshKey('t'),
                language: '',
                version: '',
                edition: '',
                conda: '',
                packages: '',
              },
            ])
          }
        >
          Add a language
        </Button>
      </div>
    </Stack>
  );
}
