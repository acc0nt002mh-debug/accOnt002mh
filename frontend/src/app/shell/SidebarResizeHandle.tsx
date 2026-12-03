import { useRef } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { SIDEBAR_MAX_WIDTH, SIDEBAR_MIN_WIDTH } from "./ShellLayoutProvider";
import { useShellLayout } from "./useShellLayout";

const KEYBOARD_RESIZE_STEP_PX = 16;
const KEYBOARD_RESIZE_LARGE_STEP_PX = 64;

export function SidebarResizeHandle() {
  const { sidebarWidth, setSidebarWidth } = useShellLayout();
  const dragStart = useRef<{ pointerId: number; startX: number; width: number } | null>(null);

  function onPointerDown(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    dragStart.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      width: sidebarWidth,
    };
    if (typeof event.currentTarget.setPointerCapture === "function") {
      event.currentTarget.setPointerCapture(event.pointerId);
    }
  }

  function onPointerMove(event: PointerEvent<HTMLDivElement>) {
    const drag = dragStart.current;
    if (drag?.pointerId === event.pointerId) {
      setSidebarWidth(drag.width + event.clientX - drag.startX);
    }
  }

  function onPointerEnd(event: PointerEvent<HTMLDivElement>) {
    if (dragStart.current?.pointerId === event.pointerId) {
      dragStart.current = null;
      if (
        typeof event.currentTarget.hasPointerCapture === "function" &&
        event.currentTarget.hasPointerCapture(event.pointerId)
      ) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    }
  }

  function onKeyDown(event: KeyboardEvent<HTMLDivElement>) {
    const step = event.shiftKey ? KEYBOARD_RESIZE_LARGE_STEP_PX : KEYBOARD_RESIZE_STEP_PX;
    if (event.key === "ArrowLeft") {
      event.preventDefault();
      setSidebarWidth(sidebarWidth - step);
    } else if (event.key === "ArrowRight") {
      event.preventDefault();
      setSidebarWidth(sidebarWidth + step);
    } else if (event.key === "Home") {
      event.preventDefault();
      setSidebarWidth(SIDEBAR_MIN_WIDTH);
    } else if (event.key === "End") {
      event.preventDefault();
      setSidebarWidth(SIDEBAR_MAX_WIDTH);
    }
  }

  return (
    <div
      aria-controls="workspace-sidebar"
      aria-label="Resize sidebar"
      aria-orientation="vertical"
      aria-valuemax={SIDEBAR_MAX_WIDTH}
      aria-valuemin={SIDEBAR_MIN_WIDTH}
      aria-valuenow={sidebarWidth}
      aria-valuetext={`${sidebarWidth} pixels`}
      className="sidebar-resize-handle"
      onKeyDown={onKeyDown}
      onPointerCancel={onPointerEnd}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerEnd}
      role="separator"
      tabIndex={0}
    />
  );
}
