// Debounce for control edits (FR-WS-04: the frontend debounces edits by up to 400 ms).

export const DEBOUNCE_MS = 400;

export function debounce<A extends unknown[]>(fn: (...args: A) => void, ms: number = DEBOUNCE_MS) {
  if (ms > DEBOUNCE_MS) throw new Error(`debounce must be at most ${DEBOUNCE_MS} ms (FR-WS-04)`);
  let timer: ReturnType<typeof setTimeout> | undefined;
  const debounced = (...args: A) => {
    if (timer !== undefined) clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  debounced.cancel = () => timer !== undefined && clearTimeout(timer);
  return debounced;
}
