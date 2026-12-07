export const ARCHIVED_CURSOR_PARAM = "archived_cursor";

export function getArchivedCursor(params: URLSearchParams): string | undefined {
  const cursor = params.get(ARCHIVED_CURSOR_PARAM);
  return cursor || undefined;
}

export function withArchivedCursor(params: URLSearchParams, cursor?: string): URLSearchParams {
  const next = new URLSearchParams(params);
  if (cursor) {
    next.set(ARCHIVED_CURSOR_PARAM, cursor);
  } else {
    next.delete(ARCHIVED_CURSOR_PARAM);
  }
  return next;
}
