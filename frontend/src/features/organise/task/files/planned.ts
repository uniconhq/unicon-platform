import { apiClient } from '@/api/client';
import { toApiError } from '@/api/problem';
import type { SaveChange } from '@/api/types';
import { tokenNow } from '../../shared/use-task-upload';
import { taskParams, type TaskPlace } from '../../shared/place';
import type { MovedFile } from '../../shared/use-save';

/** A file to add, from the disk: its name or path, its size, its bytes. */
export type Source = { path: string; size: number; read: () => Promise<Blob> };

const SOURCES = new WeakMap<File, Source>();

/**
 * A file chosen on the disk as a file to add, one source for each file, so
 * a save sent again reuses what already went through the upload door.
 */
export function sourceOf(file: File): Source {
  const known = SOURCES.get(file);
  if (known !== undefined) return known;
  const made = { path: file.name, size: file.size, read: () => Promise.resolve(file) };
  SOURCES.set(file, made);
  return made;
}

/** A file of the task as it was when a change to it was made. */
type Existing = { path: string; token: string; size: number | null };

const TREE = '/api/v1/orgs/{org}/contests/{contest}/tasks/{task}/tree';

/** Every file under a folder of the task, each with its token, listed now. */
export async function filesUnder(
  place: TaskPlace,
  folder: string,
): Promise<Existing[]> {
  const path = taskParams(place);
  let entries;
  try {
    const { data } = await apiClient.GET(TREE, {
      params: { path, query: { path: folder } },
    });
    entries = data ?? [];
  } catch (error) {
    if (toApiError(error).code === 'not_found') return [];
    throw error;
  }
  const found = await Promise.all(
    entries.map(async (entry): Promise<Existing[]> => {
      if (entry.kind === 'directory') return filesUnder(place, entry.path);
      // The listing gives each file's token as a read does; a listing that
      // does not is read past, file by file.
      const token = entry.token ?? (await tokenNow(place, entry.path));
      return token === null ? [] : [{ path: entry.path, token, size: entry.size }];
    }),
  );
  return found.flat();
}

/**
 * One file the save writes: typed text, a file's bytes, or a file the upload
 * door already holds, by its upload id and with its size; or one it removes.
 */
export type PlannedChange =
  | { path: string; token: string | null; text: string }
  | { path: string; token: string | null; source: Source }
  | { path: string; token: string | null; upload: string; size: number }
  | { path: string; token: string; remove: true };

/**
 * Changes with the files `moved` since they were planned resolved: each kept
 * as it is now, its change dropped, or, in `overwrite`, changed all the same
 * at the token it has now.
 */
export function resolvedChanges(
  planned: readonly PlannedChange[],
  moved: readonly MovedFile[],
  overwrite: ReadonlySet<string>,
): PlannedChange[] {
  return planned.flatMap((change): PlannedChange[] => {
    const file = moved.find(({ path }) => path === change.path);
    if (file === undefined) return [change];
    if (!overwrite.has(change.path)) return [];
    if ('remove' in change)
      return file.now === null ? [] : [{ ...change, token: file.now }];
    return [{ ...change, token: file.now }];
  });
}

/** Whether both write the same to the same file, whatever it held before. */
function sameChange(one: PlannedChange, other: PlannedChange): boolean {
  if (one.path !== other.path) return false;
  if ('remove' in one) return 'remove' in other;
  if ('text' in one) return 'text' in other && one.text === other.text;
  if ('upload' in one) return 'upload' in other && one.upload === other.upload;
  return 'source' in other && one.source === other.source;
}

/**
 * Whether a save that sent `sent` wrote what `planned` adds. What it takes out
 * counts only where it adds nothing: another file chosen since in the same
 * place takes out the same old one.
 */
export function wasWritten(
  planned: readonly PlannedChange[],
  sent: readonly PlannedChange[],
): boolean {
  const went = (change: PlannedChange) => sent.some((each) => sameChange(each, change));
  const added = planned.filter((change) => !('remove' in change));
  return added.length > 0 ? added.every(went) : planned.some(went);
}

/** A file's bytes as base64, the way a save carries a file that is not text. */
async function base64Of(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = '';
  for (let at = 0; at < bytes.length; at += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(at, at + 0x8000));
  }
  return btoa(binary);
}

/** The most a file may be to go inside the save itself, and the most all of them may be. */
const INLINE_FILE = 256 * 1024;
const INLINE_TOTAL = 4 * 1024 * 1024;

/**
 * The planned changes as the save's changes: text as it is, a small file's
 * bytes inside the save, a larger one by the upload `upload` gives for it, a
 * stored upload by its id, and a removal by its token.
 */
export async function fileChanges(
  planned: PlannedChange[],
  upload: (path: string, source: Source) => Promise<string>,
): Promise<SaveChange[]> {
  let inline = 0;
  const changes: SaveChange[] = [];
  for (const change of planned) {
    if ('remove' in change) {
      changes.push({
        path: change.path,
        token: change.token,
        remove: true,
        encoding: 'utf-8',
      });
    } else if ('text' in change) {
      changes.push({
        path: change.path,
        token: change.token,
        content: change.text,
        encoding: 'utf-8',
        remove: false,
      });
    } else if ('upload' in change) {
      changes.push({
        path: change.path,
        token: change.token,
        upload: change.upload,
        encoding: 'utf-8',
        remove: false,
      });
    } else if (
      change.source.size <= INLINE_FILE &&
      inline + change.source.size <= INLINE_TOTAL
    ) {
      inline += change.source.size;
      changes.push({
        path: change.path,
        token: change.token,
        content: await base64Of(await change.source.read()),
        encoding: 'base64',
        remove: false,
      });
    } else {
      changes.push({
        path: change.path,
        token: change.token,
        upload: await upload(change.path, change.source),
        encoding: 'utf-8',
        remove: false,
      });
    }
  }
  return changes;
}
