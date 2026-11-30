/*
 * Copyright (c) Microsoft Corporation.
 * Licensed under the MIT License.
 *
 * Adapted from Microsoft Data Formulator:
 * src/components/ResizeHandle.tsx
 *
 * Adaptation: replaces the MUI Box and sx styling with a native div and
 * companion CSS classes. The pointer-delta API and dead-zone behavior are
 * retained. This component is curated only; it is not wired into an
 * X-AgenticDB application.
 */

import React, { useCallback, useRef } from "react";
import "./ResizeHandle.css";

export interface ResizeHandleProps {
  /** Horizontal means left/right movement to resize a vertical edge. */
  direction: "horizontal" | "vertical";
  /** Pixel delta since the previous pointer event. */
  onResize: (delta: number) => void;
  /** Called once when an active drag ends or is cancelled. */
  onResizeEnd?: () => void;
  /** Hit target thickness in pixels. Defaults to 6. */
  thickness?: number;
  /** Movement threshold before a drag starts. Defaults to 4. */
  deadZone?: number;
}

export const ResizeHandle: React.FC<ResizeHandleProps> = ({
  direction,
  onResize,
  onResizeEnd,
  thickness = 6,
  deadZone = 4,
}) => {
  const lastPos = useRef(0);
  const startPos = useRef(0);
  const activated = useRef(false);

  const handlePointerDown = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    e.currentTarget.setPointerCapture(e.pointerId);
    const pos = direction === "horizontal" ? e.clientX : e.clientY;
    startPos.current = pos;
    lastPos.current = pos;
    activated.current = false;
  }, [direction]);

  const handlePointerMove = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (!e.buttons) return;
    const current = direction === "horizontal" ? e.clientX : e.clientY;
    if (!activated.current) {
      if (Math.abs(current - startPos.current) < deadZone) return;
      activated.current = true;
      lastPos.current = current;
    }
    const delta = current - lastPos.current;
    if (delta !== 0) {
      lastPos.current = current;
      onResize(delta);
    }
  }, [direction, onResize, deadZone]);

  const endResize = useCallback(() => {
    if (activated.current) onResizeEnd?.();
    activated.current = false;
  }, [onResizeEnd]);

  const horizontal = direction === "horizontal";

  return (
    <div
      className={horizontal
        ? "xadb-resize-handle xadb-resize-handle--horizontal"
        : "xadb-resize-handle xadb-resize-handle--vertical"}
      style={horizontal ? { width: thickness } : { height: thickness }}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={endResize}
      onPointerCancel={endResize}
    />
  );
};

