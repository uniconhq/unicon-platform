import type { DefinitionError } from '@/api/schema';
import { Toolchains } from '../../shared/Toolchains';
import type { ToolchainValues } from '../../shared/toolchain-values';
import { BuildCard } from '../BuildCard';

/** The task's `environment`, for the contestant's programs. */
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
