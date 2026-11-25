# Slash Capture: RPC + DB Mode State

Session `01a128f9-2168-70d2-8f88-9155c12d3909` | 7.98s | 11 events

| Cmd | Disposition | DB mode before→after | Emitted output |
|-----|-------------|----------------------|----------------|
| `/orch doctor` | handled | — | entry(779ch) |
| `/orch roles` | handled | — | entry(1439ch) |
| `/orch on` | handled | `∅`→`on` | notify(Orchestra tools enabled for th…) |
| `/orch orchestrate` | handled | `on`→`orchestrate` | notify(Orchestra tools and orchestrat…) |
| `/orch off` | handled | `orchestrate`→`off` | setWidget notify(Orchestra tools hidden for thi…) |

## DB snapshots

- initial: no row
- slash-3_before: no row
- slash-3_after: `on` @ 2026-10-11T03:19:41Z
- slash-4_before: `on` @ 2026-10-11T03:19:41Z
- slash-4_after: `orchestrate` @ 2026-10-11T03:19:42Z
- slash-5_before: `orchestrate` @ 2026-10-11T03:19:42Z
- slash-5_after: `off` @ 2026-10-11T03:19:43Z

## Output mechanism (verified in source)

- doctor/roles → `pi.appendEntry(orchestra-output)` → `entry_appended` (TUI: toolOutput text block)
- on/orchestrate/off → `ctx.ui.notify()` → `extension_ui_request` (TUI: notification banner)
- off also → `ctx.ui.setWidget()` → `extension_ui_request` setWidget (TUI: clears footer)

RPC does NOT drop these; all human-visible output is captured as events above.
