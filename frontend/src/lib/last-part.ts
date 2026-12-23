/** The last part of a path: `parts/small/3.in` is `3.in`. */
export function lastPart(path: string): string {
  return path.slice(path.lastIndexOf('/') + 1);
}
