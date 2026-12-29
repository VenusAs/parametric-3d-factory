"use client";

import { useEffect, useSyncExternalStore } from "react";
import { Volume2, VolumeX } from "lucide-react";

type Cue = "start" | "done" | "repair" | "export" | "error" | "cancel";
const tones: Record<Cue, readonly [number, number, number]> = {
  start: [420, 665, 0.08],
  done: [610, 975, 0.14],
  repair: [295, 525, 0.12],
  export: [900, 630, 0.1],
  error: [285, 156, 0.17],
  cancel: [395, 310, 0.06],
};
const key = "factory:sound:v1";
let audio: AudioContext | undefined;
let enabled: boolean | undefined;
const watchers = new Set<() => void>();
function state() {
  if (enabled === undefined) {
    try {
      enabled = localStorage.getItem(key) !== "off";
    } catch {
      enabled = true;
    }
  }
  return enabled;
}
function subscribe(listener: () => void) {
  watchers.add(listener);
  return () => {
    watchers.delete(listener);
  };
}

// Unlock while the gesture is still active. A download or stream can finish
// long after transient activation has expired.
function unlock() {
  if (!state() || !window.AudioContext || navigator.userActivation?.isActive === false) return;
  try {
    if (!audio || audio.state === "closed") audio = new AudioContext();
    if (audio.state === "suspended") void audio.resume().catch(() => {});
  } catch {
    // Browser policy or hardware may prevent audio playback.
  }
}

export function cue(kind: Cue) {
  if (typeof window === "undefined" || !state() || !window.AudioContext) return;
  try {
    if (!audio || audio.state !== "running") unlock();
    const ctx = audio;
    if (
      !ctx ||
      ctx.state === "closed" ||
      (ctx.state !== "running" && navigator.userActivation?.isActive === false)
    )
      return;
    const [from, to, seconds] = tones[kind];
    const tone = ctx.createOscillator();
    const gain = ctx.createGain();
    const t = ctx.currentTime;
    tone.type = kind === "error" ? "triangle" : "sine";
    tone.frequency.setValueAtTime(from, t);
    tone.frequency.exponentialRampToValueAtTime(to, t + seconds);
    gain.gain.setValueAtTime(0.0001, t);
    gain.gain.exponentialRampToValueAtTime(0.038, t + 0.009);
    gain.gain.exponentialRampToValueAtTime(0.0001, t + seconds);
    tone.connect(gain).connect(ctx.destination);
    tone.onended = () => {
      tone.disconnect();
      gain.disconnect();
    };
    tone.start(t);
    tone.stop(t + seconds + 0.01);
  } catch {
    // Text and icons remain available in browsers without Web Audio.
  }
}

export function SoundToggle({ className }: { className: string }) {
  const on = useSyncExternalStore(subscribe, state, () => true);
  useEffect(() => {
    if (!on) return;
    function prime(event: Event) {
      if (
        event.isTrusted &&
        event.target instanceof Element &&
        event.target.closest('button, [role="menuitem"]')
      )
        unlock();
    }
    document.addEventListener("click", prime, true);
    document.addEventListener("keydown", prime, true);
    return () => {
      document.removeEventListener("click", prime, true);
      document.removeEventListener("keydown", prime, true);
    };
  }, [on]);
  const Icon = on ? Volume2 : VolumeX;
  return (
    <button
      type="button"
      className={className + " sound-toggle"}
      aria-label="操作音效"
      aria-pressed={on}
      title={on ? "关闭操作音效" : "开启操作音效"}
      onClick={() => {
        enabled = !state();
        try {
          localStorage.setItem(key, enabled ? "on" : "off");
        } catch {
          /* session only */
        }
        watchers.forEach((fn) => fn());
        if (enabled) cue("start");
      }}
    >
      <Icon size={17} aria-hidden="true" />
    </button>
  );
}
