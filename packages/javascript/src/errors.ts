/** Structured errors. `code` values match the Python SDK. */
export class EnigmaBrowserError extends Error {
  readonly code: string = "enigmabrowser_error";
  readonly hint?: string;
  readonly details?: Record<string, unknown>;

  constructor(message: string, options: { hint?: string; details?: Record<string, unknown>; cause?: unknown } = {}) {
    super(message, options.cause !== undefined ? { cause: options.cause } : undefined);
    this.name = new.target.name;
    this.hint = options.hint;
    this.details = options.details;
  }

  toJSON(): Record<string, unknown> {
    return { code: this.code, message: this.message, hint: this.hint, details: this.details };
  }
}

export class ConfigurationError extends EnigmaBrowserError {
  override readonly code = "configuration_error";
}
export class InstallError extends EnigmaBrowserError {
  override readonly code: string = "install_error";
}
export class BrowserNotInstalledError extends InstallError {
  override readonly code = "browser_not_installed";
}
export class UnsupportedPlatformError extends InstallError {
  override readonly code = "unsupported_platform";
}
export class IntegrityError extends EnigmaBrowserError {
  override readonly code = "integrity_error";
}
export class LaunchError extends EnigmaBrowserError {
  override readonly code = "launch_error";
}
export class ProxyError extends EnigmaBrowserError {
  override readonly code = "proxy_error";
}
