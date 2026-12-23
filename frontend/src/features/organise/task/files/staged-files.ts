import type { DeclaredInput } from '@/api/schema';
import type { PartTransfer } from '@/api/upload/parts';
import { formatSize } from '@/lib/size';
import { lastPart } from '@/lib/last-part';
import { counted } from '@/lib/counted';
import type { TaskPlace } from '../../shared/place';
import { tokenNow } from '../../shared/use-task-upload';
import type { TaskValues } from '../task-values';
import { filesUnder, sourceOf, type PlannedChange } from './planned';
import { namedElsewhere, valueAt, type Spot } from './spots';

/**
 * A file or a folder chosen for a spot of the task, waiting for the task's
 * one save. The spot names it by `value` from the moment it is chosen, so a
 * waiting file is found by its spot's input and what the spot names; one no
 * spot names any more is not sent.
 */
export type StagedFile = Pick<Spot, 'kind' | 'input'> & {
  /** What the spot names once saved: the file's path, or the folder's, ending in `/`. */
  value: string;
  /** What it named before, which Undo puts back. */
  was: string;
  planned: PlannedChange[];
  /** What was chosen, in words: "checker.py, 2 KB" or "3 files, 12 KB". */
  summary: string;
};

/** The task's cards as they are when a file is chosen. */
type Cards = { values: TaskValues; files: readonly StagedFile[] };

/** How a card has a file chosen for one of its spots, to wait for the task's save. */
export type FileChoices = {
  place: TaskPlace;
  /** The files waiting. */
  files: readonly StagedFile[];
  choose: (spot: Spot, chosen: { files: File[]; folder: boolean }) => void;
  chooseUpload: (spot: Spot, upload: PartTransfer) => void;
  /** The spot names again what it named before its waiting file. */
  undo: (spot: Spot) => void;
};

/** The file waiting for the save at `spot`, which names `value`. */
export function waitingAt(
  files: readonly StagedFile[],
  spot: Pick<Spot, 'kind' | 'input'>,
  value: string,
): StagedFile | undefined {
  return files.find(
    (file) =>
      file.kind === spot.kind && file.input === spot.input && file.value === value,
  );
}

/** Whether the spot a file was chosen for is still there and names it. */
export function isNamed(
  values: TaskValues,
  { kind, input, value }: StagedFile,
): boolean {
  switch (kind) {
    case 'input':
      return valueAt(values, { kind, input }) === value;
    case 'run':
      return values.runs.rows.some((run) => run.cells[input] === value);
    case 'check':
      return values.checks.some((check) =>
        [check.submit[input] ?? []].flat().includes(value),
      );
  }
}

/** A file's own path: its name, or `data/a.csv` inside a folder chosen. */
function ownPath(file: File): string {
  return file.webkitRelativePath || file.name;
}

/**
 * The first folder `at(number)`, from `from` up, that holds no file or
 * folder `named` by another place. A place's folder is numbered by its row
 * or check, and once one before it is removed, the one after takes its
 * number while still naming its files in the next folder, which a new file
 * must not write over.
 */
function freeFolder(
  at: (number: number) => string,
  from: number,
  named: ReadonlySet<string>,
): string {
  for (let number = from; ; number += 1) {
    const folder = at(number);
    const inside = `${folder}/`;
    if (![...named].some((name) => name === folder || name.startsWith(inside)))
      return folder;
  }
}

/** The spot's own folder, rows and checks from 1 as the page counts them, so no two spots write one path. */
function folderOf(spot: Spot, values: TaskValues, named: ReadonlySet<string>): string {
  switch (spot.kind) {
    case 'input':
      return spot.input;
    case 'run':
      return freeFolder(
        (row) => `runs/${String(row)}/${spot.input}`,
        spot.row + 1,
        named,
      );
    case 'check': {
      const part = spot.part === null ? '' : `/${String(spot.part + 1)}`;
      return freeFolder(
        (check) => `checks/${String(check)}/${spot.input}${part}`,
        values.checks.findIndex(({ key }) => key === spot.check) + 1,
        named,
      );
    }
  }
}

/** The files `name` names, each with its token, but any still named elsewhere. */
async function filesOf(
  place: TaskPlace,
  name: string,
  named: ReadonlySet<string>,
): Promise<{ path: string; token: string }[]> {
  if (name === '' || named.has(name)) return [];
  if (name.endsWith('/')) {
    const folders = [...named].filter((other) => other.endsWith('/'));
    return (await filesUnder(place, name.slice(0, -1))).filter(
      ({ path }) =>
        !named.has(path) && !folders.some((folder) => path.startsWith(folder)),
    );
  }
  const token = await tokenNow(place, name);
  return token === null ? [] : [{ path: name, token }];
}

/** What is chosen for `spot`: what it writes, and what it replaces taken out. */
async function staged(
  place: TaskPlace,
  spot: Spot,
  { values, files }: Cards,
  chosen: Pick<StagedFile, 'value' | 'planned' | 'summary'>,
): Promise<StagedFile> {
  const current = valueAt(values, spot);
  // A file still waiting is not in the task, so what it would have replaced goes.
  const was = waitingAt(files, spot, current)?.was ?? current;
  const named = namedElsewhere(values, spot);
  // A folder is all it holds, so what an earlier one of its name left goes too.
  const going = chosen.value.endsWith('/') ? [was, chosen.value] : [was];
  const old = new Map(
    (await Promise.all(going.map((name) => filesOf(place, name, named))))
      .flat()
      .map((file) => [file.path, file.token]),
  );
  return {
    ...chosen,
    kind: spot.kind,
    input: spot.input,
    was,
    planned: [
      ...chosen.planned,
      ...[...old]
        .filter(([path]) => !chosen.planned.some((change) => change.path === path))
        .map(([path, token]) => ({ path, token, remove: true as const })),
    ],
  };
}

/** Files chosen on the disk for `spot`: one, or a folder's. */
export async function stageFiles(
  place: TaskPlace,
  spot: Spot,
  { files, folder }: { files: File[]; folder: boolean },
  cards: Cards,
): Promise<StagedFile> {
  const at = folderOf(spot, cards.values, namedElsewhere(cards.values, spot));
  const planned: PlannedChange[] = [];
  for (const file of files) {
    const path = `${at}/${ownPath(file)}`;
    planned.push({ path, token: await tokenNow(place, path), source: sourceOf(file) });
  }
  const first = planned[0]?.path ?? '';
  const [top = '', ...inside] = first.slice(at.length + 1).split('/');
  const size = formatSize(files.reduce((sum, file) => sum + file.size, 0));
  return staged(place, spot, cards, {
    planned,
    // Files dropped on their own, not in a folder, make up the spot's folder.
    value: !folder ? first : inside.length === 0 ? `${at}/` : `${at}/${top}/`,
    summary: folder
      ? `${counted(files.length, 'file')}, ${size}`
      : `${files[0]?.name ?? ''}, ${size}`,
  });
}

/** Whether an upload is one a file setting can take: a single file, not in a folder. */
export function uploadFits(declared: DeclaredInput, path: string): boolean {
  return declared.type === 'file' && path !== '' && !path.includes('/');
}

/** An upload the door holds and no save has used yet, chosen for the file `spot`. */
export async function stageUpload(
  place: TaskPlace,
  spot: Spot,
  { id, path, size }: Pick<PartTransfer, 'id' | 'path' | 'size'>,
  token: string | null,
  cards: Cards,
): Promise<StagedFile> {
  return staged(place, spot, cards, {
    value: path,
    planned: [{ path, token, upload: id, size }],
    summary: `${lastPart(path)}, ${formatSize(size)}`,
  });
}
