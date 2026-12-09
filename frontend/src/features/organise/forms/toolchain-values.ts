import { freshKey, isRecord, namedTwice, textOf } from './values';

/** One language of an `environment`, its lists one entry a line. */
export type ToolchainValues = {
  key: string;
  language: string;
  version: string;
  edition: string;
  conda: string;
  packages: string;
};

const lines = (node: unknown) =>
  Array.isArray(node) ? node.map(textOf).join('\n') : '';

/** An `environment` as rows. */
export function readToolchains(node: unknown): ToolchainValues[] {
  if (!isRecord(node)) return [];
  return Object.entries(node).map(([language, entry]) => {
    const given = isRecord(entry) ? entry : {};
    return {
      key: freshKey('t'),
      language,
      version: textOf(given['version']),
      edition: textOf(given['edition']),
      conda: lines(given['conda']),
      packages: lines(given['packages']),
    };
  });
}

/** What keeps a save back: two rows for one language, which the request holds once. */
export function toolchainProblems(toolchains: readonly ToolchainValues[]): string[] {
  return namedTwice(
    toolchains.map((row) => row.language.trim()),
    (language) => `Two toolchains are for “${language}”. Keep one.`,
    'Two toolchains have no language.',
  );
}

const listOf = (value: string) => {
  const entries = value
    .split('\n')
    .map((entry) => entry.trim())
    .filter((entry) => entry !== '');
  return entries.length === 0 ? undefined : entries;
};

/** The `environment` as the request holds it, or none when no language is named. */
export function environmentOf(
  toolchains: readonly ToolchainValues[],
): Record<string, unknown> | undefined {
  if (toolchains.length === 0) return undefined;
  return Object.fromEntries(
    toolchains.map((row) => {
      const entry: Record<string, unknown> = {};
      const version = row.version.trim();
      const edition = row.edition.trim();
      const conda = listOf(row.conda);
      const packages = listOf(row.packages);
      if (version !== '') entry.version = version;
      if (edition !== '') entry.edition = edition;
      if (conda !== undefined) entry.conda = conda;
      if (packages !== undefined) entry.packages = packages;
      return [row.language.trim(), entry];
    }),
  );
}
