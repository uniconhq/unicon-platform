import type { DefinitionError } from '@/api/types';
import { Toolchains } from '../forms/Toolchains';
import type { ToolchainValues } from '../forms/toolchain-values';
import { BuildCard } from './BuildCard';

/** The task's `environment`, for the entrant's programs. */
export function ToolchainsCard({
  toolchains,
  errors,
  disabled,
  onChange,
}: {
  toolchains: ToolchainValues[];
  errors: readonly DefinitionError[];
  disabled: boolean;
  onChange: (toolchains: ToolchainValues[]) => void;
}) {
  return (
    <BuildCard
      id="environment"
      title="Toolchains"
      line="The version each language is run with and the packages it installs."
    >
      <Toolchains
        toolchains={toolchains}
        errors={errors}
        disabled={disabled}
        onChange={onChange}
      />
    </BuildCard>
  );
}
