# Curated component notes

Source: Data Formulator 0.7.0 snapshot, src/components/ResizeHandle.tsx.
Target V2 responsibility: React workspace layout and resizable panel edge.
The target path is proposed as frontend/src/components/layout/ResizeHandle.tsx; no X-AgenticDB frontend currently exists in this workspace.

The adaptation preserves direction, delta callbacks, pointer capture, and the dead zone. It replaces MUI Box/sx with a native div and CSS, and ends a drag on pointer cancellation. It has no dependency beyond React and the imported CSS.

Integration remains outstanding: place it inside a positioned panel; clamp dimensions in the owning layout; decide the visible handle theme; add keyboard and screen-reader resizing behavior; and run the frontend build and interaction checks in the actual Vite application.

The component is not evidence that the workspace shell or panel-resizing feature is implemented.

## Final audit: behavior and limitations

Compared with the available local Data Formulator source, the derivative preserves horizontal/vertical pointer deltas, the 6 px default hit thickness, 4 px dead zone, pointer capture, and the `onResize`/`onResizeEnd` callback shape. Before the dead zone is crossed, no resize callback runs; the first movement beyond it resets the delta origin, so the threshold movement is discarded instead of causing a jump.

Actual changes: MUI `Box`/`sx` is replaced by a native `div`, CSS classes, and the companion stylesheet; pointer capture targets `currentTarget`; `onPointerCancel` uses the same drag-ending callback as pointer-up; CSS adds `touch-action: none`, `user-select: none`, and a theme-neutral accent variable. No business logic was added.

Pointer review: capture is requested on pointer-down, and pointer-move continues only while `buttons` is nonzero. Pointer-up and pointer-cancel clear the active flag; the end callback fires only if the dead zone was crossed. There is no `onLostPointerCapture` handler, so unexpected capture loss can leave the drag active without an end callback. The parent must clamp dimensions; this component does not.

Accessibility gaps: the rendered `div` is not focusable and has no separator/splitter role or accessible name; keyboard resizing is absent; screen readers receive no orientation, value, or resize feedback. Before integration, define focus and splitter semantics, keyboard behavior, accessible orientation/current/min/max value feedback, and announce changes. These are recommendations for a later integration task; this audit did not change the component.

No frontend package exists in this workspace. TypeScript build, pointer interaction, pointer-capture-loss, keyboard, and assistive-technology checks were not run. Production readiness is not claimed.
