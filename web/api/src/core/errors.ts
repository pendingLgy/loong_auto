export interface ResponseBody {
  code?: number | string;
  msg?: string;
  data?: unknown;
}

export class HttpRequestError extends Error {

  data:ResponseBody | null | undefined

  constructor(message: string, data?: ResponseBody | null, public readonly status?: number | string) {
    super(message);
    this.data = data
    this.name = "HttpRequestError";
  }
}

export class HttpTimeoutError extends HttpRequestError {
  constructor(message = "HttpTimeoutError", data?: ResponseBody | null) {
    super(message,data);
    this.name = "HttpTimeoutError";
  }
}

export class HttpUnauthorizedError extends HttpRequestError {
  constructor(message = "HttpUnauthorizedError", data: ResponseBody | null) {
    super(message, data,401);
    this.name = "HttpUnauthorizedError";
  }
}

export class HttpRefreshTokenExpiredError extends HttpRequestError {
  constructor(message = "HttpRefreshTokenExpiredError", data?: ResponseBody | null) {
    super(message, data, 401);
    this.name = "HttpRefreshTokenExpiredError";
  }
}

export class HttpServerError extends HttpRequestError {
  constructor(message = "HttpServerError", data?: ResponseBody | null) {
    super(message, data, 500);
    this.name = "HttpServerError";
  }
}
