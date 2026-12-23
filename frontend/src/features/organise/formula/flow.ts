import type { GraphBox, GraphWire } from '../flow/graph';

/**
 * Of the names a line reads, as written, the ones of `names` it reads, in
 * the order it first reads each: `small.score` reads the group `small`.
 */
export function sourcesOf(
  read: readonly string[],
  names: ReadonlySet<string>,
): string[] {
  return [
    ...new Set(
      read
        .map((name) => (names.has(name) ? name : name.split('.')[0]))
        .filter((name): name is string => name !== undefined && names.has(name)),
    ),
  ];
}

export type FlowAbout = { name: string; kind: string; description?: string };

/** The names first read on the left, with one wire each into this formula. */
export function flowOf(
  read: readonly string[],
  names: ReadonlyMap<string, Omit<FlowAbout, 'name'>>,
  about: FlowAbout,
): { boxes: GraphBox[]; wires: GraphWire[] } {
  const sources = sourcesOf(read, new Set(names.keys()));
  return {
    boxes: [
      ...sources.map((name): GraphBox => ({
        id: `source:${name}`,
        title: name,
        role: 'input',
        kind: names.get(name)?.kind ?? '',
        description: names.get(name)?.description,
        ports: [{ name, side: 'out' }],
      })),
      {
        id: 'self',
        title: about.name,
        kind: about.kind,
        description: about.description,
        role: 'output',
        ports: sources.map((name) => ({ name, side: 'in' })),
      },
    ],
    wires: sources.map((name) => {
      const fields = [
        ...new Set(
          read
            .filter((each) => each.startsWith(`${name}.`))
            .map((each) => each.slice(name.length + 1)),
        ),
      ];
      return {
        from: `source:${name}`,
        fromPort: name,
        to: 'self',
        toPort: name,
        label: fields.length === 0 ? undefined : fields.join(', '),
      };
    }),
  };
}
