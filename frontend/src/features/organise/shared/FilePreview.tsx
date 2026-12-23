import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { queryView } from '@/api/query';
import type { FileContent, TreeEntry, UploadInfo } from '@/api/schema';
import { BodyText } from '@/ui/BodyText';
import { Button } from '@/ui/Button';
import { OutLink } from '@/ui/OutLink';
import { Loaded } from '@/ui/feedback/Loaded';
import { Group } from '@/ui/layout';
import { formatSize } from '@/lib/size';
import { saveFile } from '@/lib/save-file';
import { lastPart } from '@/lib/last-part';
import {
  fileQuery,
  treeQuery,
  type FilePlace,
  type ListedPlace,
  type VersionPlace,
} from './place';
import classes from './FilePreview.module.css';

/**
 * A file of a task shown to be read, never edited. An upload, or a file too
 * big to read here, downloads as a link to the download door, which streams
 * it whatever its size.
 */

const FIRST_LINES = 12;
/** For a text with few long lines. */
const FIRST_CHARACTERS = 2_000;
const READ_AT_MOST = 1024 * 1024;

function blobOf(file: FileContent): Blob {
  if (file.encoding === 'utf-8')
    return new Blob([file.content], { type: 'text/plain' });
  const binary = atob(file.content);
  const bytes = new Uint8Array(binary.length);
  for (let at = 0; at < binary.length; at += 1) bytes[at] = binary.charCodeAt(at);
  return new Blob([bytes]);
}

function firstOf(text: string): { shown: string; more: boolean } {
  const lines = text.split('\n');
  let shown = lines.slice(0, FIRST_LINES).join('\n');
  if (shown.length > FIRST_CHARACTERS) shown = shown.slice(0, FIRST_CHARACTERS);
  return { shown, more: shown.length < text.replace(/\n$/, '').length };
}

/**
 * Download is a link to the download door where the file has one (`href`), as
 * every other download of the place is, and otherwise saves the bytes read.
 */
function Shown({
  name,
  text,
  href,
  onDownload,
}: {
  name: string;
  /** The text, or null for bytes that are not text. */
  text: string | null;
  href: string | null;
  onDownload: () => void;
}) {
  const [all, setAll] = useState(false);
  const first = text === null ? null : firstOf(text);
  return (
    <>
      {text === null || first === null ? (
        <BodyText tone="secondary">It is not text, so it is not shown here.</BodyText>
      ) : text === '' ? (
        <BodyText tone="secondary">It is empty.</BodyText>
      ) : (
        <pre className={classes.text} aria-label={`What ${name} holds`} tabIndex={0}>
          {all ? text : first.shown}
          {!all && first.more && '\n…'}
        </pre>
      )}
      <Group gap={6} align="stretch">
        {first?.more === true && (
          <Button size="xs" variant="secondary" onClick={() => setAll(!all)}>
            {all ? 'Show less' : 'Show all'}
          </Button>
        )}
        {href !== null ? (
          <OutLink href={href} label={`Download ${name}`}>
            Download
          </OutLink>
        ) : (
          <Button
            size="xs"
            variant="secondary"
            onClick={onDownload}
            label={`Download ${name}`}
          >
            Download
          </Button>
        )}
      </Group>
    </>
  );
}

function Head({ name, size }: { name: string; size: number | null }) {
  return (
    <p className={classes.head}>
      <span className={classes.name}>{name}</span>
      {size !== null && <span className={classes.size}>{formatSize(size)}</span>}
    </p>
  );
}

/** For a file the page does not read whole; nothing where there is no `href`. */
function DownloadLink({ path, href }: { path: string; href: string | null }) {
  if (href === null) return null;
  return (
    <Group gap={6} align="stretch">
      <OutLink href={href} label={`Download ${lastPart(path)}`}>
        Download
      </OutLink>
    </Group>
  );
}

/** A version's files are listed and downloaded only, never read here. */
function VersionFile({
  path,
  title = lastPart(path),
  size,
  href,
}: {
  path: string;
  title?: string;
  size: number | null;
  /** Where the server says the file downloads, or null while unknown. */
  href: string | null;
}) {
  return (
    <section className={classes.part} aria-label={title}>
      <Head name={title} size={size} />
      <DownloadLink path={path} href={href} />
    </section>
  );
}

export function ListedVersionFile({
  place,
  path,
}: {
  place: VersionPlace;
  path: string;
}) {
  const folder = path.includes('/') ? path.slice(0, path.lastIndexOf('/')) : '';
  const listed = useQuery(treeQuery(place, folder));
  const entry = listed.data?.find((each) => each.path === path);
  return (
    <VersionFile
      path={path}
      size={entry === undefined ? null : (entry.upload?.size ?? entry.size)}
      href={entry?.href ?? null}
    />
  );
}

/**
 * One saved file, read once it is shown. A file too big to read here is not
 * read at all, downloaded at the link its listing gave (`href`, at the commit
 * that last changed it), so the link fetches the file whose size was shown
 * whatever has been saved since.
 */
function SavedFile({
  place,
  path,
  title = lastPart(path),
  size,
  upload,
  href,
}: {
  place: FilePlace;
  path: string;
  /** What the file is called here, such as the part of a run it is. */
  title?: string;
  size: number | null;
  upload: UploadInfo | null;
  /** Where the listing the file was found in says it downloads, or null. */
  href: string | null;
}) {
  const big = upload === null && size !== null && size > READ_AT_MOST;
  // An upload reads as its pointer, which is small, and says its version.
  const read = useQuery({ ...fileQuery(place, path), enabled: !big });
  const name = lastPart(path);

  return (
    <section className={classes.part} aria-label={title}>
      <Head name={title} size={upload?.size ?? size} />
      {upload !== null ? (
        <>
          <BodyText tone="secondary">
            It was uploaded, so it is shown by its size rather than as text.
          </BodyText>
          <DownloadLink path={path} href={read.data?.href ?? null} />
        </>
      ) : big ? (
        <>
          <BodyText tone="secondary">It is too big to show here.</BodyText>
          <DownloadLink path={path} href={href} />
        </>
      ) : (
        <Loaded view={queryView(read)} compact>
          {(file: FileContent) => (
            <Shown
              name={title}
              text={file.encoding === 'utf-8' ? file.content : null}
              href={file.href}
              onDownload={() => saveFile(name, blobOf(file))}
            />
          )}
        </Loaded>
      )}
    </section>
  );
}

function FolderLevel({
  place,
  path,
  chosen,
  onChoose,
}: {
  place: ListedPlace;
  path: string;
  chosen: TreeEntry | null;
  onChoose: (entry: TreeEntry) => void;
}) {
  const view = queryView(useQuery(treeQuery(place, path)));
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  return (
    <Loaded view={view} compact>
      {(entries: TreeEntry[]) => {
        return entries.length === 0 ? (
          <BodyText tone="secondary">It is empty.</BodyText>
        ) : (
          <ul className={classes.tree}>
            {[...entries]
              .sort((a, b) =>
                a.kind === b.kind
                  ? a.path.localeCompare(b.path, undefined, { numeric: true })
                  : a.kind === 'directory'
                    ? -1
                    : 1,
              )
              .map((entry) => {
                const name = lastPart(entry.path);
                if (entry.kind === 'directory') {
                  const opened = open.has(entry.path);
                  return (
                    <li key={entry.path}>
                      <button
                        type="button"
                        className={classes.entry}
                        aria-expanded={opened}
                        onClick={() =>
                          setOpen((before) => {
                            const next = new Set(before);
                            if (opened) next.delete(entry.path);
                            else next.add(entry.path);
                            return next;
                          })
                        }
                      >
                        <span aria-hidden="true">{opened ? '▾ ' : '▸ '}</span>
                        {name}/
                      </button>
                      {opened && (
                        <FolderLevel
                          place={place}
                          path={entry.path}
                          chosen={chosen}
                          onChoose={onChoose}
                        />
                      )}
                    </li>
                  );
                }
                return (
                  <li key={entry.path}>
                    <button
                      type="button"
                      className={classes.entry}
                      aria-pressed={chosen?.path === entry.path}
                      onClick={() => onChoose(entry)}
                    >
                      {name}
                      <span className={classes.size}>
                        {' '}
                        {formatSize(entry.upload?.size ?? entry.size ?? 0)}
                      </span>
                    </button>
                  </li>
                );
              })}
          </ul>
        );
      }}
    </Loaded>
  );
}

/** `path` "" is the whole of the place, every file it holds. */
export function SavedFolder({
  place,
  path,
  title = lastPart(path),
  heading = `${title}, a folder`,
  onChoose,
}: {
  place: ListedPlace;
  path: string;
  title?: string;
  heading?: string;
  onChoose?: (entry: TreeEntry) => void;
}) {
  const [chosen, setChosen] = useState<TreeEntry | null>(null);
  return (
    <section className={classes.part} aria-label={title}>
      <Head name={heading} size={null} />
      <FolderLevel
        place={place}
        path={path}
        chosen={chosen}
        onChoose={(entry) => {
          setChosen(entry);
          onChoose?.(entry);
        }}
      />
      {chosen !== null &&
        (place.kind === 'version' ? (
          <VersionFile
            key={chosen.path}
            path={chosen.path}
            title={path === '' ? chosen.path : chosen.path.slice(path.length + 1)}
            size={chosen.upload?.size ?? chosen.size}
            href={chosen.href}
          />
        ) : (
          <SavedFile
            key={chosen.path}
            place={place}
            path={chosen.path}
            title={path === '' ? chosen.path : chosen.path.slice(path.length + 1)}
            size={chosen.size}
            upload={chosen.upload}
            href={chosen.href}
          />
        ))}
    </section>
  );
}

/** A saved file or folder, whichever `entry` is; `title` calls a folder. */
export function SavedEntry({
  place,
  entry,
  title,
}: {
  place: FilePlace;
  entry: TreeEntry;
  title?: string;
}) {
  return entry.kind === 'directory' ? (
    <SavedFolder place={place} path={entry.path} title={title} />
  ) : (
    <SavedFile
      place={place}
      path={entry.path}
      size={entry.size}
      upload={entry.upload}
      href={entry.href}
    />
  );
}
