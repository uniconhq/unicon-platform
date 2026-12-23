/** A number of things in words: "1 run", "3 runs", or "2 entries" with `many` given. */
export function counted(count: number, one: string, many = `${one}s`): string {
  return `${String(count)} ${count === 1 ? one : many}`;
}
