/** One runtime per application tab. Disk persistence is independent of RAM. */
import { createSession, type AsrSession } from "./session";

/** Warn instead of silently swallowing teardown failures. */
function logTeardownFailure(what: string): (error: unknown) => void {
  return (error: unknown) => {
    console.warn(`[gamas] tinyasr: ${what} failed.`, error);
  };
}

export class TinyAsrRuntimeManager {
  private pending: Promise<AsrSession> | null = null;
  private users = 0;
  private timer: ReturnType<typeof setTimeout> | undefined;
  constructor(private readonly create = createSession, private readonly idleMs = 30000) {}

  acquire(): Promise<AsrSession> {
    clearTimeout(this.timer);
    this.users += 1;
    if (!this.pending) {
      const pending: Promise<AsrSession> = this.create().catch(error => {
        if (this.pending === pending) this.pending = null;
        throw error;
      });
      this.pending = pending;
    }
    return this.pending;
  }

  release(): void {
    this.users = Math.max(0, this.users - 1);
    if (this.users) return;
    this.suspend();
    this.timer = setTimeout(() => this.reset(), this.idleMs);
  }

  unload(): void {
    void this.pending?.then(session => session.cancel()).catch(logTeardownFailure("cancel on pagehide"));
  }

  suspend(): void {
    void this.pending?.then(session => { if (!this.users && session.isBusy()) session.cancel(); }).catch(logTeardownFailure("suspend"));
  }

  reset(): void {
    clearTimeout(this.timer);
    const previous = this.pending;
    this.pending = null;
    void previous?.then(session => session.dispose()).catch(logTeardownFailure("dispose"));
  }
}

export const tinyAsrRuntime = new TinyAsrRuntimeManager();

// A hidden/closed document must not hold a microphone/inference worker alive.
// The guard installs at most once per document (re-imports/HMR join it) and
// can be removed again with `disposeTinyAsrRuntimePagehide`.
let pagehideHandler: (() => void) | null = null;

export function installTinyAsrRuntimePagehide(): void {
  if (typeof window === "undefined" || pagehideHandler) return;
  pagehideHandler = () => tinyAsrRuntime.unload();
  window.addEventListener("pagehide", pagehideHandler);
}

export function disposeTinyAsrRuntimePagehide(): void {
  if (!pagehideHandler) return;
  window.removeEventListener("pagehide", pagehideHandler);
  pagehideHandler = null;
}

installTinyAsrRuntimePagehide();
