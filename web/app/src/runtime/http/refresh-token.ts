export interface TokenManagerOptions {
  getAuthHeaders: () => HeadersInit | undefined | Promise<HeadersInit | undefined>;
  refreshToken: () => Promise<unknown>;
  onSessionExpired?: () => void;
}

export class TokenManager {
  private inflight: Promise<void> | null = null;
  private expiredNotified = false;

  constructor(private readonly options: TokenManagerOptions) {}

  async getHeaders(): Promise<Headers> {
    // 如果正在刷新，先等刷新结束再取最新 headers，避免带旧 token 并发撞 401
    if (this.inflight) {
      try {
        await this.inflight;
      } catch {
        // 刷新失败交由调用方处理或抛错
      }
    }
    const raw = await this.options.getAuthHeaders();
    return new Headers(raw);
  }

  async refresh(): Promise<void> {
    if (!this.inflight) {
      this.inflight = (async () => {
        try {
          await this.options.refreshToken();
          this.expiredNotified = false;
        } catch (err) {
          if (!this.expiredNotified) {
            this.expiredNotified = true;
            this.options.onSessionExpired?.();
          }
          throw err;
        } finally {
          this.inflight = null;
        }
      })();
    }

    return this.inflight;
  }
}
