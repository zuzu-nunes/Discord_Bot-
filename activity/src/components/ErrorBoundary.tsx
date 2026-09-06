import { Component, type ErrorInfo, type ReactNode, useState } from "react";

/** A detailed, timestamped error page shown for boot failures and any
 * uncaught render error. Gives the player a way out (Reload) and a one-tap
 * "Copy details" so a useful report can be pasted into a bug channel. */
export function ErrorScreen({
  title = "Something went wrong",
  message,
  details,
  at,
  onRetry,
  retryLabel = "Try again",
}: {
  title?: string;
  message: string;
  details?: string;
  /** When the error occurred (defaults to now). */
  at?: Date;
  /** Retry IN PLACE, without reloading the page. Offered first when present,
   * because for a boot failure inside Discord a reload is often the thing that
   * broke: the Activity iframe only gets one shot at the RPC handshake, and
   * reloading it again just repeats the failure. */
  onRetry?: () => void;
  retryLabel?: string;
}) {
  const [copied, setCopied] = useState(false);
  const when = at ?? new Date();
  const stamp = when.toLocaleString();

  const report = [
    "Activity error report",
    `Time: ${when.toISOString()} (${stamp})`,
    `Message: ${message}`,
    `URL: ${safe(() => window.location.href)}`,
    `User agent: ${safe(() => navigator.userAgent)}`,
    details ? `\nDetails:\n${details}` : "",
  ]
    .filter(Boolean)
    .join("\n");

  async function copy() {
    try {
      await navigator.clipboard.writeText(report);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      /* clipboard blocked — the details are visible below to copy manually */
    }
  }

  return (
    <div className="error-screen" role="alert">
      <div className="error-screen-icon" aria-hidden>⚠️</div>
      <h1 className="error-screen-title">{title}</h1>
      <p className="error-screen-msg">{message}</p>
      <p className="error-screen-time">🕒 {stamp}</p>
      <div className="error-screen-actions">
        {onRetry && (
          <button className="error-screen-btn primary" onClick={onRetry}>
            ↻ {retryLabel}
          </button>
        )}
        <button
          className={`error-screen-btn${onRetry ? "" : " primary"}`}
          onClick={() => window.location.reload()}
        >
          ⟳ Reload page
        </button>
        <button className="error-screen-btn" onClick={copy}>
          {copied ? "✓ Copied" : "📋 Copy details"}
        </button>
      </div>
      {details && (
        <details className="error-screen-details">
          <summary>Technical details</summary>
          <pre>{details}</pre>
        </details>
      )}
    </div>
  );
}

function safe(fn: () => string): string {
  try {
    return fn();
  } catch {
    return "(unavailable)";
  }
}

interface BoundaryState {
  error: Error | null;
  componentStack: string | null;
  at: Date | null;
}

/** Catches uncaught render errors anywhere below it and shows ErrorScreen
 * instead of a blank/frozen iframe. */
export class ErrorBoundary extends Component<{ children: ReactNode }, BoundaryState> {
  state: BoundaryState = { error: null, componentStack: null, at: null };

  static getDerivedStateFromError(error: Error): Partial<BoundaryState> {
    return { error, at: new Date() };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    this.setState({ componentStack: info.componentStack ?? null });
    // Surface in the console too for live debugging.
    console.error("Uncaught render error:", error, info.componentStack);
  }

  render() {
    const { error, componentStack, at } = this.state;
    if (!error) return this.props.children;
    const details = [error.stack, componentStack && `Component stack:${componentStack}`]
      .filter(Boolean)
      .join("\n\n");
    return (
      <ErrorScreen
        title="The arcade hit an error"
        message={error.message || String(error)}
        details={details || undefined}
        at={at ?? undefined}
      />
    );
  }
}
