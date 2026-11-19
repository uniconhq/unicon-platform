import type { DefinitionError } from '@/api/types';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { IconButton } from '@/ui/IconButton';
import { Textarea } from '@/ui/Textarea';
import { TextInput } from '@/ui/TextInput';
import { Stack } from '@/ui/layout';
import { FieldBox } from '../contest/ContestFile';
import type { TaskValues, ToolchainValues } from '../forms/task-values';
import { isUnder } from '../problem-path';
import { BuildCard } from './BuildCard';
import { freshKey } from './scoring-model';
import classes from './task.module.css';

/**
 * The task's `environment`: each language's toolchain version and the
 * packages it installs. What is offered and allowed is the forge's to say.
 */
export function ToolchainsCard({
  toolchains,
  errors,
  disabled,
  onChange,
}: {
  toolchains: ToolchainValues[];
  /** What the forge said of the last save, on the language it is about or atop the card. */
  errors: readonly DefinitionError[];
  disabled: boolean;
  onChange: (change: Partial<TaskValues>) => void;
}) {
  const set = (key: string, change: Partial<ToolchainValues>) =>
    onChange({
      toolchains: toolchains.map((row) =>
        row.key === key ? { ...row, ...change } : row,
      ),
    });
  return (
    <BuildCard
      id="environment"
      title="Toolchains"
      line="The version each language is run with and the packages it installs."
    >
      <Stack gap="md">
        {errors
          .filter((error) => error.path.length === 1 && error.path[0] === 'environment')
          .map((error) => (
            <BodyText key={error.message}>{error.message}</BodyText>
          ))}
        {toolchains.map((row) => {
          const said = errors
            .filter((error) =>
              isUnder(error.path, ['environment', row.language.trim()]),
            )
            .map((error) => error.message)
            .join(' ');
          return (
            <FieldBox key={row.key} name={`toolchain-${row.language.trim()}`}>
              <div className={classes.grid}>
                <TextInput
                  label="Language"
                  value={row.language}
                  placeholder="python"
                  onChange={(language) => set(row.key, { language })}
                  disabled={disabled}
                />
                <TextInput
                  label="Version"
                  value={row.version}
                  onChange={(version) => set(row.key, { version })}
                  disabled={disabled}
                />
                <Textarea
                  label="Conda packages"
                  description="One a line."
                  value={row.conda}
                  rows={2}
                  onChange={(conda) => set(row.key, { conda })}
                  readOnly={disabled}
                />
                <Textarea
                  label="Packages"
                  description="One a line."
                  value={row.packages}
                  rows={2}
                  onChange={(packages) => set(row.key, { packages })}
                  readOnly={disabled}
                />
              </div>
              {said !== '' && <BodyText>{said}</BodyText>}
              <IconButton
                sign="✕"
                label={`Remove ${row.language.trim() || 'this toolchain'}`}
                disabled={disabled}
                onClick={() =>
                  onChange({
                    toolchains: toolchains.filter((each) => each.key !== row.key),
                  })
                }
              />
            </FieldBox>
          );
        })}
        <div>
          <Button
            variant="secondary"
            disabled={disabled}
            onClick={() =>
              onChange({
                toolchains: [
                  ...toolchains,
                  {
                    key: freshKey('t'),
                    language: '',
                    version: '',
                    conda: '',
                    packages: '',
                  },
                ],
              })
            }
          >
            Add a language
          </Button>
        </div>
      </Stack>
    </BuildCard>
  );
}
