import type { Params } from "./types";

/**
 * Commit parameter edits synchronously, before React renders the next frame.
 * Only the parameter controls subscribe. The scene, report and code viewer
 * have no work until the build state or the actual model changes.
 */
export class ParameterDraft {
  private values: Params = {};
  private readonly listeners = new Set<() => void>();
  private readonly gestures = new Set<string>();
  private commit: (() => void) | null = null;
  private timeout: number | null = null;
  private frame: number | null = null;

  get pending() {
    return this.commit !== null;
  }

  private clearSchedule() {
    if (this.timeout !== null) window.clearTimeout(this.timeout);
    if (this.frame !== null) cancelAnimationFrame(this.frame);
    this.timeout = this.frame = null;
  }

  cancel() {
    this.clearSchedule();
    this.commit = null;
  }

  // A slow frame can outlast the idle timeout. Wait for two presentation
  // opportunities so queued input and its rAF flush can invalidate this job.
  private schedule() {
    this.clearSchedule();
    if (!this.commit || this.gestures.size) return;
    const expected = this.commit;
    this.timeout = window.setTimeout(() => {
      this.timeout = null;
      this.frame = requestAnimationFrame(() => {
        this.frame = requestAnimationFrame(() => {
          this.frame = null;
          if (this.commit !== expected || this.gestures.size) return;
          this.commit = null;
          expected();
        });
      });
    }, 300);
  }

  defer(commit: () => void) {
    this.commit = commit;
    this.schedule();
  }

  readonly gesture = (key: string, active: boolean) => {
    if (active) {
      this.gestures.add(key);
      this.clearSchedule();
    } else if (this.gestures.delete(key) && !this.gestures.size) {
      this.schedule();
    }
  };

  readonly snapshot = () => this.values;

  readonly subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  replace(values: Params) {
    if (this.values === values) return;
    this.values = values;
    this.listeners.forEach((listener) => listener());
  }

  merge(changes: Params) {
    const next = { ...this.values, ...changes };
    this.replace(next);
    return next;
  }
}
