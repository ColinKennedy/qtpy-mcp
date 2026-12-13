# Long-running PySide6 QML stability plan

The reported instability occurs in long-running QML applications that repeatedly create, display, hide and destroy UI objects while qtpy-mcp is running. Prioritize PySide6 and test the incident's exact PySide6, shiboken6 and Qt builds when available. Keep the other supported bindings in short regression coverage and expand their soak coverage if evidence warrants it.

## What a passing run must demonstrate

| Guarantee | Evidence |
| --- | --- |
| Stability | The GUI and renderer make progress through sustained use, idle periods and recovery. Resources stay within the declared budget and the process exits normally. |
| Correctness | Every acknowledged edit reaches the intended document, record, node or port exactly as requested. Rejected and cancelled edits leave persisted state unchanged. |
| Non-interference | Installing, observing and removing the probe preserves the application’s behavior. Compare action recipients, focus, bindings, destruction, data and timing with the same workflow driven directly in Qt. |

Prioritize custom components, reentrant callbacks and real node-editor rendering in short reproductions. Then run their combined workflow for a working day and across multiple days. Keep a separate result for each guarantee. A clean exit alone cannot establish data integrity.

## Reproduce the lifecycle

- Build a reusable fixture that creates and destroys Loader children, dynamic components, nested dialogs and popups, Quick windows, and Qt widgets hosting Quick content. Include virtualized delegates with stable model keys. Use separate operations for hiding, detaching, reparenting, recycling and destroying objects. Confirm what happened through state changes and destruction signals.
- Reuse the standalone churn and Loader regressions for short checks. Drive the new fixture through real RPC using the incident's mix of discovery, snapshots, property reads and writes, input, capture, waits and signals. Exercise retained refs, fresh refs, registry clears and client reconnects without restarting the host. Check that identical names and recycled delegates never redirect an action to a different instance.
- Pair an app-only run with an idle-probe run and an active-client run on the same build. Record backend, dimensions, GPU, scale, versions, window ownership, probe startup method and exact operation schedule. Match the incident environment first, then run a current supported PySide6 build and repeat inside Nuke or Houdini where the host ships PySide6.

## Build one long-lived application

Keep an ApplicationWindow, an editable sentinel field and an independent event log alive for the entire run. Have an ordinary user action open a tool panel with a tab stack, a virtualized list and a detail editor loaded on selection. The editor can open a confirmation popup with a nested menu and tear off a second window. A Python host adapter can create a sibling QWidget containing a QQuickWidget or a QQuickView in a window container. Keep a second, visually similar panel alive to detect misdirected operations. Exercise each branch alone before combining them.

Give each engine, window, panel and child a monotonically increasing birth number, even when names, geometry and model keys repeat. Log primitive values from the app side for creation, visibility, visual parent, owning window, focus, model key, input receipt, changes and destruction. Paint a deterministic color patch and generation number in each panel. Keep the log bounded in memory and stream it to disk. Holding wrappers in the observer can hide the very PySide6 failure under investigation.

### Repeatable user journey

1. Open panel A, edit a row, open a popup and menu, dismiss the menu, then hide and show the panel. Verify the draft and birth number survive. Check the sentinel and panel B after every mutation.
2. Switch tabs while the next editor loads. Reparent the surviving editor into a floating window and back. Then close the floating window and confirm which objects were actually destroyed.
3. Reopen the popup, unload its owner, and immediately create an identically named replacement. Probe old refs before and after deferred deletion, then after a full snapshot. Acquire new refs and complete an edit on the replacement.
4. Destroy A, leave B usable, idle, and repeat with A and B exchanged. Periodically destroy the child engine and its host too. Never restart the main application to restore a clean state within a run.

Use fixture acknowledgements to schedule each transition, then add seeded timing jitter. Run a second variant with ordinary event processing and no forced GC. In a diagnostic variant, alternate QML garbage collection, Python GC and deferred deletes at named boundaries. Record which boundary preceded the first divergence.

## Business application fixture

Use a synthetic workflow editor with a project tree, searchable record table, node canvas, property inspector, thumbnail browser and detachable preview. Open two documents with identical display names and distinct IDs. Editing a record updates its graph and preview. A background job publishes versioned updates while the user edits. Use a local disposable store with no external business effects.

Keep an independent expected-state model in the driver. Before each change record the intended document ID, record key, node and port IDs, revision and operation ID. Have the fixture journal attempted and committed changes separately, including rejected duplicates. Compare this journal, the UI and the reopened file with the expected state. A probe response or screenshot cannot serve as the only evidence of a successful write.

### Repeatable business workflow

1. Open two projects in separate engines. Give each an engine-local selection service and a shared Python-backed project catalog. Replace a context property while a detached inspector remains open. Verify only catalog changes propagate across projects. Reload one engine and check for stale connections or duplicate notifications in the survivor.
2. Populate a Python QAbstractItemModel with a lazy tree and a sorted, filtered proxy table. Fetch another page, expand a branch and edit a selected record while a worker queues an insert above it. Apply model mutations on the owning thread. Exercise moves, removals, proxy invalidation and a reset while an editor is dirty. Check the source key behind each displayed row.
3. Reject an invalid value, cancel a valid draft, then save one valid revision. Introduce a conflicting remote revision before the next save. Give the fixture a deterministic conflict policy requiring explicit resolution. Verify no silent overwrite, duplicate submission or unintended loss of the draft.
4. Connect two ports, move a group, edit a node property and undo and redo each command. Save, close and reopen. Compare canonical records, edges, positions and revision history. Check the other document stayed unchanged.

## Priority scenarios for custom components

Build equivalent scenes with stock QML and custom components. Vary one implementation at a time so a failure can be reduced to a particular ownership, painting or input path.

| Component | Exercise | Check |
| --- | --- | --- |
| Python-registered QQuickItem | Expose properties, notify signals, overloaded slots and a custom hit shape. Create through QML and through Python with explicit ownership. Drop external Python references, swap parents and unload the engine. | Log creation, callback thread, notification count and destruction. Verify a point inside the bounding rectangle but outside the hit shape follows Qt’s actual routing. Reacquire surviving items after GC. |
| Composite control | Build a reusable numeric editor with aliases, bindings, validators, a custom indicator, internal Loader and popup. Replace the skin and editor while typing or stepping. | Compare keyboard, pointer, tool and direct property paths separately. Verify validation, cursor, focus and notification counts. Change the upstream model afterward to detect accidentally severed bindings on paths meant to preserve them. |
| Painted or scene graph item | Draw the same nodes and edges with QQuickPaintedItem and, where supported, a custom QQuickItem using updatePaintNode. Rebuild geometry, textures and layers while resizing or hiding the window. | Record paint and frame generations, thread IDs and resource creation and release. Keep GUI object inspection on the GUI thread. Check for stale geometry, blank frames, duplicate textures and callbacks after teardown. |
| Asynchronous image provider | Delay thumbnail A, request B, deliver B first, then complete A after its delegate is reused or its engine closes. Repeat with cache hits, cancellation and failed loads. | Match displayed pixels to the record and request generation. Check outstanding jobs drain and late results cannot overwrite B or reach a destroyed receiver. |
| Embedded native surface | Place a window container beside a Quick inspector inside a dock. Float, reparent, hide, collapse to zero size and restore while a popup overlaps it. | Check focus transfer, clipping, input routing and visible pixels independently of the captured surface. Document unsupported capture boundaries for the selected backend. |

## Priority scenarios for a rendered node editor

Test both a tree of QML node and port items and a single custom canvas that paints many logical nodes. A painted port may have no QObject of its own. In that case target the canvas by ref and the port by coordinates. Verify the recipient from the graph event log. Do not infer per-node discovery support from a correct screenshot.

1. **Establish ground truth.** Start with a two-node graph with colored input and output ports, a curved edge, a selection border and a grid. Add overlapping nodes, collapsed groups, a minimap, clipped content and a translucent selection rectangle. Generate deterministic 100- and 1,000-node graphs with labeled offscreen landmarks. Record visible node and edge counts separately from total graph size.
2. **Check transforms and picking.** Pan to negative scene coordinates and zoom to 25%, 100% and 200%. Independently calculate expected viewport positions from the known graph transform. Click the center and just inside and outside each port, drag a connection, rubber-band select, and move a group. Compare the selected IDs, final positions and edge endpoints. Repeat after scrolling an enclosing panel and changing dock offsets.
3. **Interrupt a gesture.** Delete a destination port, collapse its group, open a context menu, or replace the document during a drag. Cancel with Escape and start a second drag. Check no dangling or duplicate edge, stuck pointer grab, lost selection or command in the wrong undo history.
4. **Compare what the user sees.** Capture item, window, host and recording frames while panning and after settling. Compare with an independent visible-desktop capture where available. Sample solid landmark interiors with a declared color and position tolerance, verify edge continuity and clipping, and check frame IDs advance during animation. A valid PNG or nonblank image alone is insufficient.
5. **Recreate the rendering surface.** Move the floating canvas between monitors at 100%, 125%, 150% and 200% scale where available, including a monitor left of the primary. Resize across the boundary, redock, minimize, restore and return from display sleep. Record logical geometry, physical image dimensions and device pixel ratio before and after. Repeat port picking and cropped capture without restarting.
6. **Isolate backend effects.** Run the native default first. Compare software rendering and basic versus threaded render loops in separate supported standalone processes. Include a compiled shader variant when available. Record the actual backend, GPU and scene graph invalidation and initialization events. Keep DCC defaults intact. Report missing variants as unverified.

## Priority scenarios for reentrancy

[Interactor](../src/qtpy_mcp/probe/interactor.py) and [expectations](../src/qtpy_mcp/probe/expectations.py) process Qt events while an operation is in progress. Use fixture barriers at handler entry, before commit, after commit and before return. Log nesting depth, request ID, target birth number and revision at entry and exit. Require evidence that the second event ran inside the first operation.

| Trigger | Controlled interruption | Expected evidence |
| --- | --- | --- |
| Save opens validation | Compare a nonblocking QML dialog with a QWidget dialog running a nested event loop. While open, issue a second save, cancel or close the parent. | A disabled or rejected second submission commits nothing. Accept commits once. Cancellation commits nothing. A separate watchdog bounds the modal path. |
| Change notification destroys its caller | A property setter emits a signal that unloads its editor and creates a replacement. Compare immediate handler execution, queued delivery and deferred deletion. | Record the last valid receiver and any committed effect. No access to a deleted wrapper, duplicate effect or continuation on the replacement. |
| Cascading binding updates | A change recalculates totals, resorts the proxy, changes selection and refreshes the inspector. Deliver a worker result between selection and refresh. | Compare the bounded notification sequence with direct Qt. Check the final totals, selection key, draft owner and absence of a feedback loop. |
| Nested wait or capture | During a wait or grab, let a timer open a menu and a second client request a snapshot, close the view or stop a recording. | Each request completes or reports a bounded error. Check response correlation, callback depth, pending work and the next independent operation. |
| Interrupted acknowledgement | Disconnect before delivery, after handler entry and after durable commit but before the reply. Reconnect and query the journal before considering a retry. | Distinguish a missing reply from a missing commit. Record ambiguous outcomes explicitly. Verify one client action caused at most one submission and no implicit replay. Test application-level duplicate rejection separately. |

## Observation and recovery controls

- Compare app alone, installed idle probe, read-only client and active client on the same scheduled workload. Drive user actions directly in the first three arms. In the active arm replace each corresponding action once with its RPC equivalent. Compare at acknowledged milestones so small timing differences do not look like corruption.
- Instrument a cheap getter, a slow getter, a lazy initializer and a synthetic getter with a harmless side-effect counter. Run discovery, snapshot, property inspection, accessibility, locator generation and capture individually. Record which getters each tool invokes and how often. Separate explicit reads from incidental evaluation. Check whether observation changes focus, selection, dirty state, model fetches, binding evaluation or object lifetime.
- Compare clean client exit, abrupt client termination, late attach, reconnect and probe restart without restarting the application. Repeat while a draft is open and a background update is queued. Verify the draft, application signal connections and callbacks survive, and old probe callbacks do not accumulate.
- Repeat the smallest divergence with the observer counters disabled and with direct Qt calls. Preserve a control failure as evidence of an application or fixture issue until the probe’s contribution can be isolated.

## First experiments on PySide6

These are hypotheses from the probe and regression tests, including the stacked wrapper and capture changes. Previous local stress runs exercised busy scenes and several teardown paths. See [QML support and coverage](QML_STATUS.md) for the current tool matrix. Start with isolated comparisons that can expose gradual growth, stale results or incorrect actions even when the process exits normally.

### 1. Measure retention when a client rarely takes full snapshots

The finder holds even nonmatching Quick wrappers. RefRegistry deduplicates by Python identity, so a new subtree each cycle differs from repeatedly searching a fixed popup in [the owner test](../tests/test_qml_popup_owner_lifetime.py). In [introspector.py](../src/qtpy_mcp/probe/introspector.py), a rooted snapshot returns before the full snapshot clears the registry.

- Keep one root and rebuild 100 children per cycle. Search for one permanent sentinel, then for a missing name to force traversal without registering new matches. Compare a fixed scene, churn without discovery, find only, rooted snapshots, and full snapshots every cycle or every 100 cycles. Repeat with popup owners and SpinBox indicators.
- At each idle boundary count refs, reverse entries, held wrappers, live native children and [kept Quick windows](../src/qtpy_mcp/probe/_quick.py) separately. Check before and after a final full snapshot of the quiescent scene. Compare with the equivalent populated baseline because the snapshot registers fresh refs.
- Report growth per thousand destroyed children within one generation separately from retention across clears. A strong reference lasting until clear is deliberate. Investigate whether a realistic find-only client grows indefinitely, whether destroyed windows leave the kept set, and whether a clear invalidates unrelated live objects when reacquired.

### 2. Check both layers of signal storage

[_QmlSpy in app_control.py](../src/qtpy_mcp/probe/app_control.py) reads QSignalSpy by increasing index. The Python event list has a limit and can be cleared. Check whether the underlying spy continues to store the full history.

- Emit numbered, fixed-size payloads from the editor faster than the client reads them. Confirm which spy implementation actually ran. Compare the QML path with a Python-exposed signal and a no-spy control. Mark an unselected path unverified.
- Compare no reads until the end, regular reads, reads with clear, and stopping and restarting each block. Cross the event limit by one and then by many blocks. Measure native count, returned sequence range, cumulative drops, memory and time for the first read after a long idle.
- Destroy the sender between emission and read, recreate the same name, then read and stop the old spy. Require no replacement events in the old stream, no duplicate delivery after clear, and successful monitoring of the new sender. Check resource release after explicit stop and after probe shutdown separately.

### 3. Force genuine delegate reuse

[The lifetime test](../tests/test_qml_lifetime.py) changes a model key on a live item. [The churn scene](../tests/fixtures/qml/churn_stress.qml) varies list length. Neither demonstrates a delegate entering and leaving the reuse pool.

- Use a small viewport, ListView reuseItems enabled and 1,000 then 10,000 keyed rows. Scroll a non-current row out of range and back. Require onPooled and onReused evidence for the same birth number with a different key. Repeat with reuse disabled and with insert, remove, sort and model reset.
- Retain a ref, a recorded locator and the intended key separately. Compare reads while pooled, after reuse and after destruction. A live QObject ref may follow the delegate. Record that behavior separately from a key-based operation. Re-resolve by key before editing and verify the app changed exactly that row once. Replay a scoped locator with duplicate labels in the sibling panel and check the actual recipient.

### 4. Interrupt capture while the host survives

[Embedded capture](../src/qtpy_mcp/probe/_quick.py) can retain unfinished grabs until ready or owner destruction. Extend [the completion tests](../tests/test_capture_embedded_quick_window.py) to repeated real renders.

- Start an embedded grab, then hide the tab before completion. Keep the window hidden and alive over several idle periods. Compare reshow, owner destruction, and replacing only its content. Exercise ready and destruction in both orders before queued cleanup runs. Record outstanding count, age and completion reason. Require return to baseline after completion or destruction and event drainage.
- Alternate popup open, Escape, outside click and owner removal while capturing the item, window and host. Compare decoded landmark pixels, crop and generation against the acknowledged frame. Distinguish an in-flight old frame from a stale frame requested after replacement settled. Record fallback use and verify that the next capture succeeds.
- Start a recording of A while B animates. Destroy A between ticks, recreate it at the same coordinates, and stop the old recording. Decode frames and check for B or replacement pixels, frame order and terminal error. Compare manual stop, duration expiry followed by collection, and an uncollected recording across reconnect. [RecordingManager](../src/qtpy_mcp/probe/recording.py) keeps stopped results for collection. Check capacity recovery after collection.

## Further lifecycle boundaries

Run one perturbation per experiment. Only combine passing cases in the overnight journey.

| Case | Trigger | Evidence to require |
| --- | --- | --- |
| Asynchronous Loader cancellation | Request A, switch to B during Loading, deactivate, then request A again. Repeat with a failed source followed by a good one and with a StackView pop during an enter transition. | Prove the intended overlap occurred. Only the final request supplies the settled editor. Count completed and cancelled loads separately. Check surviving bindings and first discovery after recovery. |
| Visual versus QObject ownership | Move a live child between two Quick windows while leaving its QObject parent intact. Separately recreate the QWidget host or unload the original owner. | Compare visual tree, object tree, hit coordinates and screenshots. Use destruction evidence to decide whether the old ref should work. The former location must no longer activate the child. |
| Input across teardown | In [QuickInput.drag](../src/qtpy_mcp/probe/_quick_input.py), moves pump events before release. Remove the source, destination, or entire receiver on press, mid-move or during hold. Also replace a text field on its first edit and a SpinBox on its first step. | Log press, move, release, cancellation and committed effects. Check that the next ordinary click and keystroke work, no button stays grabbed and a replacement receives no unintended continuation. Separate accepted input that destroys its own target from failure before delivery. |
| Popup focus stack | Open dialog → menu → submenu. Close one level at a time, then repeat with the parent destroyed during the exit animation. Compare active and background windows, item overlays and separate popup windows where supported. | Record active window, active focus item, popup visibility and recipient before and after each key. Compare against direct Qt input with the same focus. A background Escape alone cannot establish a probe defect. |
| Orphaned overlays | Request a highlight with capture, then invalidate the item between overlay creation and screenshot. Compare timed expiry, early stop and duration zero in an isolated process. | [Highlighter](../src/qtpy_mcp/probe/highlight.py) stores the overlay before capture. Check whether a failed call leaves a visible overlay with no returned ID. Count overlays, timers and top-level windows after cleanup. |
| Nested RPC and generation changes | While client A waits for a property, signal or grab, have B take a rooted or full snapshot, replace the target, then emit only from its replacement. Disconnect A before dispatch and separately after the fixture acknowledges entry. | Extend [concurrent RPC coverage](../tests/test_qml_concurrent_rpc.py). Correlate request IDs with app effects. Distinguish expired refs from destroyed objects and already-started work from queued requests. Require a bounded outcome, no false satisfaction of an object-specific wait and a responsive reconnect. |
| Probe restart in a surviving host | Leave a spy, recording, pending grab and timed highlight active individually, then together. Shut down the probe while the app continues emitting, start a fresh probe, and finally exit normally. | Compare with a client-only reconnect. Track old callbacks, timers, registrations and retained resources. Verify one response and one effect per fresh request. Record any cross-session ID collisions separately from same-session ref expiry. |
| Embedded host churn | In Nuke, alternate two panels, float and redock, switch layouts and reopen a same-named panel with a popup active. Compare QQuickWidget, top-level view and window container. | Verify visible host pixels against captured landmarks, independent panel state and clean exit. Keep a no-probe host control for focus and host warnings. Record unavailable host variants explicitly. |

## Extended operation schedule

Use the same host process throughout each arm, including idle intervals. Preserve unsaved work across pauses. Use a separate supervisor for progress checks and artifact rotation. The following durations are proposed test workloads, not measured results.

| Duration | Workload | Checkpoint |
| --- | --- | --- |
| Short CI pass | Run one deterministic edit, component replacement, nested callback, graph connection, capture and normal close on PySide6. | Require each intended transition and compare the saved graph with the independent model. |
| 30 minutes | Alternate quiet editing with rapid panel creation, graph panning, popup churn and delayed thumbnails. Run each suspected trigger in isolation first. | Repeat the same small reference graph every five minutes. Compare lookup, click, save and capture latency at equal scene size. |
| 8-hour working day | Repeat eight hour-long blocks of 35 minutes of editing, 10 minutes of model refresh and graph navigation, 10 minutes idle and 5 minutes of cleanup and measurement. Rotate documents and detach panels. | At each hour verify the journal and unchanged sibling document. Compare the first action after idle with steady-state actions. |
| 12-hour overnight | Run two hours of activity, leave a dirty inspector and hidden graph alive for eight hours, then resume with a burst of updates and edits for two hours. | Check the first frame, first discovery, first click and first save before any diagnostic snapshot can clear refs. Repeat separately with display sleep where supported. |
| 72-hour endurance | Alternate working-day blocks with unattended periods, project reloads, client restarts and background job bursts. Keep one document and one spy alive across days. Rotate short-lived editors and recordings. | Compare identical daily checkpoints, then stop the long-lived spy, release resources, close normally and reopen the saved documents in a fresh verifier. |

### Detect gradual degradation

- Measure GUI heartbeat, frame intervals, first-frame time after restore, RPC and save latency, CPU at idle, private memory, Python allocations, native handles and GPU memory where observable. Track live editors, pending image jobs, outstanding grabs, recording bytes, queued updates and callback invocations per single model change. Record unsupported metrics explicitly.
- Alternate large and small documents, image dimensions and graph densities. Return to the same small scene after every batch. Compare retained object counts with memory high-water marks and post-idle plateaus. If memory grows while counts stabilize, collect allocator or GPU evidence before attributing fragmentation or a leak.
- Set latency, heartbeat, memory and frame-time budgets before the long run using repeated control measurements and the target application’s requirements. Store the thresholds with the build and workload. If a budget is unknown, publish measurements and leave that guarantee unverified. Track tail latency and worst stalls separately from averages.
- Keep bounded logs with rolling files and periodic state digests. Preserve the interval around the first divergence, including the last good checkpoint. Replay from a fresh process and from the same accumulated state. A short replay may miss a failure that requires hours of retained history.

## Run and measure

- Start with a short deterministic pass, a 30-minute run while developing, and a seeded overnight run. Use normal app timing and a faster churn variant. Preserve regular idle periods so deferred deletes, garbage collection and render work can run. Keep the same process alive throughout each run.
- Log the seed, elapsed time, phase, operation, ref generation, popup and window counts, creation and destruction counts, and last confirmed results. Sample memory and native handle counts after warmup and after each idle period. Track registry size, outstanding recordings and spies, heartbeat gaps and RPC latency. Compare sustained growth against the app-only control.
- Fail on unexpected errors, wrong-target effects, unexplained missing or duplicate events, hangs, native faults and abnormal shutdown. After churn, close the probe and app normally and capture output through process exit. Keep the last completed operation and native stack if available, then replay a shorter prefix and reduce the scene.

## Decide what to investigate

1. Start with standalone PySide6 6.5.3 to match the Nuke build previously exercised, then 6.12.1 for comparison. Record the exact incident build separately if identified. Run each arm in a fresh supervised process with the same schedule. Use 10 warmup cycles and 100 measured cycles as an initial screen. Run real-window focus and rendering checks on a visible desktop.
2. Count opportunities as well as outcomes. A test that never observed pooling, an outstanding grab or a mid-gesture replacement is inconclusive. Save the last acknowledged transition and the next scheduled operation. Use an external watchdog so a blocked GUI thread cannot certify its own progress.
3. Compare equal batches at the same quiescent state. Report private bytes, handles, retained counts, median and p95 RPC times, and longest heartbeat gap alongside completed cycles. If growth persists over three batches, repeat with a longer idle and one feature disabled. Check whether resources plateau or return after explicit cleanup. A high process memory watermark alone does not establish a leak.
4. Preserve the first wrong recipient, invalid live wrapper, native fault, hang or shutdown failure immediately. Replay the same seed, shorten the failing prefix, remove unrelated tools and compare direct Qt, idle probe and active RPC. Keep intermittent failures with their occurrence counts even if subsequent runs pass. Promote the smallest confirmed case to a regression before proposing a fix.

## Deliverables

Add a reusable fixture and reproducible driver, a short PySide6 CI check and an opt-in soak command. Publish a result per build, host, component implementation, render backend and duration. Include the seed, operation counts, actual overlap evidence, data comparisons, resource trends, declared budgets and minimal reproducers. Mark stability, correctness and non-interference individually as passed, failed or unverified. Link any fixes to the scenario that reproduced them. Update the [QML support matrix](QML_STATUS.md) with confirmed coverage and remaining gaps.
