"use client";

import { useLayoutEffect, useRef, type ComponentPropsWithoutRef } from "react";

type Props = Omit<ComponentPropsWithoutRef<"input">, "type" | "value" | "onChange" | "defaultValue"> & {
  value: number;
  onValue: (value: number) => void;
  onGesture: (active: boolean) => void;
};

const adjustKeys = new Set([
  "ArrowLeft",
  "ArrowRight",
  "ArrowUp",
  "ArrowDown",
  "PageUp",
  "PageDown",
  "Home",
  "End",
]);

// Let the native thumb follow the pointer immediately. Commit only the most
// recent value to React per frame and flush the trailing value before submit.
export function FrameRange({ value, onValue, onGesture, ...props }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const pending = useRef<number | null>(null);
  const frame = useRef<number | null>(null);
  const callback = useRef(onValue);
  const gesture = useRef(onGesture);
  const held = useRef(false);
  useLayoutEffect(() => {
    callback.current = onValue;
    gesture.current = onGesture;
    if (input.current && pending.current === null && input.current.valueAsNumber !== value)
      input.current.value = String(value);
  });
  useLayoutEffect(
    () => () => {
      if (frame.current !== null) cancelAnimationFrame(frame.current);
      pending.current = frame.current = null;
      if (held.current) gesture.current(false);
      held.current = false;
    },
    [props.disabled],
  );

  function flush() {
    if (frame.current !== null) cancelAnimationFrame(frame.current);
    const latest = pending.current;
    pending.current = frame.current = null;
    if (latest !== null && Number.isFinite(latest)) callback.current(latest);
  }

  function begin() {
    if (!held.current) gesture.current(true);
    held.current = true;
  }

  function finish() {
    flush();
    if (held.current) gesture.current(false);
    held.current = false;
  }

  return (
    <input
      {...props}
      ref={input}
      type="range"
      defaultValue={value}
      onChange={(event) => {
        pending.current = event.currentTarget.valueAsNumber;
        if (frame.current === null) frame.current = requestAnimationFrame(flush);
      }}
      onPointerDown={(event) => {
        if (!event.isPrimary || event.button !== 0) return;
        if (event.currentTarget.hasPointerCapture(event.pointerId) === false && event.isTrusted)
          event.currentTarget.setPointerCapture(event.pointerId);
        begin();
      }}
      onPointerUp={finish}
      onPointerCancel={finish}
      onLostPointerCapture={finish}
      onBlur={finish}
      onKeyDown={(event) => {
        if (adjustKeys.has(event.key)) begin();
      }}
      onKeyUp={finish}
    />
  );
}
