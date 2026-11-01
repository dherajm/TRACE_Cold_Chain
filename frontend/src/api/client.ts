// Fetch wrapper (Technical Design §10.2): base URL, Bearer header, JSON, and the error body of §13.1 mapped to
// `ApiError`. A 401 tells the session to end. The token travels only in the Authorization header (EC-AUTH-10).

export const API_BASE: string = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly field: string | null,
  ) {
    super(message);
  }
}

export interface ClientOptions {
  token: string | null;
  onUnauthorized?: () => void;
  fetchImpl?: typeof fetch;
  base?: string;
}

/** Map any failed response to an ApiError, using the server's error body when it has one. */
export async function toApiError(response: Response): Promise<ApiError> {
  try {
    const body = await response.json();
    const error = body?.error;
    if (error && typeof error.code === "string") {
      return new ApiError(response.status, error.code, String(error.message ?? ""), error.field ?? null);
    }
  } catch {
    // not JSON: fall through to a generic error
  }
  return new ApiError(response.status, "HTTP_ERROR", `request failed (${response.status})`, null);
}

export async function request<T>(
  method: string,
  path: string,
  options: ClientOptions,
  body?: unknown,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.token) headers.Authorization = `Bearer ${options.token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  let response: Response;
  try {
    response = await (options.fetchImpl ?? fetch)(`${options.base ?? API_BASE}${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "the TRACE server cannot be reached", null);
  }
  if (!response.ok) {
    const error = await toApiError(response);
    if (error.status === 401) options.onUnauthorized?.();
    throw error;
  }
  return (await response.json()) as T;
}
