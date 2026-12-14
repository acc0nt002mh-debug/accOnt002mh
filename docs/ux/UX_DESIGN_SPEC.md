# X-AgenticDB UX design specification

Status: working UI direction for incremental implementation; not a change to Data Engineering or privacy architecture.

## Domain language

- **Project** is the current persisted durable boundary for Sources, Dataset Versions, and Workflow. The API and model expose Projects. There is no separate Session or Conversation entity in the current backend contract.
- **Session/Conversation** is not a user-facing object until a distinct domain model and API exist. “New Session” currently creates a Project; the UI should say “New Project”.
- **Workflow** summarizes persisted Data Engineering state; it does not start work by opening the sidebar.
- **Job** is an asynchronous operation and owns its progress, cancellation, and outcome.
- **Dataset Version** is immutable published output backed by validation performed at publication. The UI does not imply continuous revalidation.

## Application shell

1. **Global header:** brand/home link, route breadcrumbs, current Project selector, and a keyboard-visible focus state. Project selector remains available on Home and Project routes.
2. **Activity Bar:** Projects and Workflow only while those areas have working routes/contracts. Labels accompany icons; disabled activities explain why they are unavailable. Do not add Agent/Data Science navigation before their readiness gates.
3. **Contextual sidebar:** active Projects in the Projects view; Workflow stages in the Workflow view. The same Project ID remains in route/context when activities change. Collapse and resize preferences stay presentation-only.
4. **Main workspace:** page title, one primary action, clear information order, bounded content width, and distinct empty/loading/error/stale states.

## Home and Project overview

- Home is a Project entry/selection surface. Explain that Project keeps Sources and workflow together. Use “New Project” consistently.
- Project overview shows name/status, counts returned by `ProjectOut.counts`, and the API-derived Workflow next action. It also provides a direct Sources link. No fabricated timestamp or readiness claim.
- If the Project has no Sources, the next action should lead to Sources. If a stored Source awaits conversion, use the backend-provided action. If a later stage has no action, state that the capability is not available yet; do not call it ready.
- On Workflow refresh failure with cached state, label the data stale and provide retry. Only show update time from a real query timestamp.

## Design-system direction

Keep the existing CSS and React stack. Centralize type sizes, spacing, surface/text/border/status colors, radii, elevations, focus, and shell dimensions as CSS variables. Reuse current buttons, fields, badges, EmptyState, ErrorPanel, QueryBoundary, ModalDialog, and HashText. Use restrained surfaces instead of nested cards. Status must include text in addition to color. Keep keyboard focus visible and respect reduced motion.

## Responsive behavior

- Desktop: fixed header, narrow Activity Bar, resizable sidebar, centered main workspace.
- Tablet/mobile: no page-wide accidental horizontal scroll; keep Project selection and primary action reachable. Sidebar becomes a bounded, closable panel or collapses with the activity control. Main content reflows; wide tables remain intentionally bounded in their own region.
- Required verification widths: 1920×1080, 1440×900, 1280×800, 1024×768, 768×1024, 390×844.

## Source, Job, Version, and privacy language

- “Stored” and “integrity verified” are distinct states. Upload completion says: “Source stored. Dataset Version has not been created yet.”
- Source rows show concise intake, integrity, and latest conversion state. Full Job stage history belongs in a Job detail surface, not in a tall row.
- Errors show stable safe code/stage/category, whether the original Source remains, and an available safe next action. No stack frame, exception message, SQL text, filesystem path, raw row, or parser excerpt appears in user UI.
- Conversion/profile operations remain local. Planner is deterministic and proposal-only today; it is not an LLM Agent or executor. Model context uses the ADR-0006 allowlist and contains no raw rows or example values by default.

## Dataset Version information architecture (future Milestone 4)

Use a compact Version header and separate Overview, Schema, Profile, Preview (only after API exists), and Lineage (only after API exists). Show hashes with copy/full-value disclosure. Schema and profile remain bounded and preserve exact/approximate accuracy labels. Profile JSON is a secondary technical disclosure, not the default view. Planner is a separate experimental proposal workspace and must not imply execution.

## Current implementation gate

Milestone 1 targets the shell, Project terminology/selection, Project overview, and workflow sidebar shell. Screens 03 and 07–34 remain assigned to later milestones. No browser screenshot gate passes until safe synthetic API interception is available and final captures have been reviewed.
