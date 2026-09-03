---
name: codesysskill
description: Open, inspect, program, analyze, build, back up, restore, save, close, and exit offline CODESYS IDE projects on Windows. Use when Codex must safely operate a CODESYS project through the in-IDE bridge; read, create, or update ST PRG/FUNCTION_BLOCK/FUNCTION/METHOD objects; read DUT/GVL candidates, create supported STRUCTURE/ENUMERATION/ALIAS/UNION/GVL objects, and update only data objects whose evidence grants write authorization; index lexical references and review change impact; compile and collect diagnostics; create or verify guarded snapshots; restore an explicitly authorized offline baseline; or manage the IDE lifecycle without online PLC operations.
---

# CODESYS Skill

Operate CODESYS projects through deterministic external scripts and a manually started bridge inside the already open IDE. Keep PLC operations offline unless the user separately authorizes an online action.

## Safety rules

- Verify the exact project path and CODESYS PID before closing a project or exiting an IDE. Require `--codesys-pid` when multiple IDE processes could match.
- Save before close or exit by default. Use `--no-save` only when the user explicitly asks to discard unsaved changes.
- Never replace graceful close or exit with `taskkill`, `Stop-Process`, or forced termination unless the user explicitly authorizes a forced shutdown after understanding possible data loss.
- Do not log in, download, force variables, change device configuration, or operate PLC hardware through this skill.
- Before changing ST, read the target object and pass its `contentHash` as `--expected-hash`. Prefer `apply-st-change` so failed builds are rolled back.
- Before changing a write-authorized DUT or GVL, read it, require `writeAuthorized: true`, and pass its `contentHash` as `--expected-hash`. Prefer `apply-data-change`; never delete a business POU, DUT, or GVL through this skill.
- Before a maintenance backup or restore, bind the operation to the exact canonical project path, bridge session, and CODESYS PID. Do not run another modifying bridge CLI while `project_guard.py` owns the project maintenance lock.
- If `--operation-id` is supplied, use a lowercase opaque value of 1-128 ASCII characters; it must start with a letter/number, may contain only `.`, `_`, and `-`, and must not end in `.`.
- Restore a `.project` file only through `project_guard.py`; `project_store.py` is an internal primitive whose required quiescence and checked-replacement callbacks cannot themselves discover IDE/session state. Never replace an open project file.
- Project files belong to the user's current workspace, never to the installed Skill directory. Do not resolve or construct a user project below `%CODEX_HOME%\skills\codesysskill`; obtain the exact project path from the current task/workspace and canonicalize it before use.
- Only while developing this Skill in the `CodesysSkill` repository, resolve the integration fixture from that repository root as exact canonical `testPRG/CodesysTestPRG.project`. A same-name copy does not inherit authorization. In that repository, do not open, read, write, or test `git6-8-1/HCPPLC_Robot_5_30.project` while executing the plan. In other workspaces, do not assume either fixture path exists or is authorized.

## Open a project

Resolve a real CPython 3.10 or newer interpreter. Do not rely on the WindowsApps `python.exe` placeholder.

Run:

```powershell
python scripts/codesys_project.py open "C:\path\Project.project"
```

Apply this sequence:

1. Resolve exactly one `.project` file.
2. Reuse `<project-directory>\.codesys-ide.json` when it points to an existing `CODESYS.exe`.
3. Probe uninstall registry entries, common Program Files layouts, and PATH only when the cache is missing, invalid, or `--refresh` is specified.
4. Choose the newest discovered installation by version; accept `--codesys-exe` for an explicit installation.
5. Detect an existing CODESYS window containing the project filename and return `already_open` instead of starting another IDE.
6. Start CODESYS with the official `--project=<path>` argument and persist `.codesys-ide.json` after the project window appears.

Use `discover` to inspect or refresh the cached executable without opening another project:

```powershell
python scripts/codesys_project.py discover "C:\path\Project.project"
python scripts/codesys_project.py open "C:\path\Project.project" --dry-run
```

## Install the in-IDE bridge

Run a dry installation before writing:

```powershell
python scripts/install_bridge.py "C:\path\Project.project" --dry-run
python scripts/install_bridge.py "C:\path\Project.project"
```

Review conflicts before using `--force`. Stop the exact Bridge and resolve every queued or processing request before a real update; the installer permits dry-run inspection but refuses to publish while the bound Bridge is running, process liveness is indeterminate, or request work is pending. Installer and CLI request admission share the project ready mutex; the CLI re-reads and verifies session/path/PID inside that lock before publishing a queue file. Runtime files are individually replaced atomically, then a schema-2 bundle manifest is the final commit. The generic `%LOCALAPPDATA%\CODESYS\ScriptDir\StartCodesysBridge.py` wrapper holds the same mutex while it verifies the manifest implementation ID, exact file set, sizes, and SHA-256 values before executing `bridge_entry.py`. A partial install or wrapper/bundle version mismatch therefore refuses startup. The wrapper resolves `projects.primary.path`; it does not hardcode a project or IDE version.

By default, ask the user to load the project and manually run `工具/Tools → 脚本/Scripting → Scripts → StartCodesysBridge` after every IDE/project-session reopen and after bridge files are updated. If the user explicitly asks Codex to start it, use PID-bound Windows accessibility identities for that exact menu path, never screen coordinates or a request-supplied script path; then verify a new `sessionId`, exact `projectPath`, and exact PID.

The entry registers a 250 ms `System.Windows.Forms.Timer` in `AppDomain.CurrentDomain`, then returns immediately and claims at most one allow-listed request per tick. Handler execution uses the CODESYS IDE thread; synchronous Automation API calls such as Build can temporarily block IDE interaction. The external CLI uses durable `processing` state and request polling so a long call is not blindly retried, but this is not asynchronous IDE execution.

## Bridge commands

Run the installed `.codesys-bridge\bridge_cli.py`:

```powershell
python bridge_cli.py status
python bridge_cli.py project-state
python bridge_cli.py probe-capabilities
python bridge_cli.py read-device-tree --max-depth 8 --max-nodes 1000
python bridge_cli.py list-st-objects
python bridge_cli.py read-st-object --path "Application.Main_PRG"
python bridge_cli.py create-st-object --parent-path "Application" --name CodexTest_PRG --object-type PRG --declaration-file declaration.st --implementation-file implementation.st
python bridge_cli.py update-st-object --path "Application.Main_PRG" --expected-hash HASH --implementation-file implementation.st
python bridge_cli.py delete-st-method --guid METHOD_GUID --expected-hash HASH
python bridge_cli.py list-data-objects
python bridge_cli.py read-data-object --path "Application.MyDut"
python bridge_cli.py create-data-object --parent-path "Application" --name MyDut --object-type STRUCTURE --declaration-file dut.st
python bridge_cli.py update-data-object --guid DUT_GUID --expected-hash HASH --declaration-file dut.st
python bridge_cli.py build-project --timeout 120
python bridge_cli.py apply-st-change --change-operation update --path "Application.Main_PRG" --expected-hash HASH --implementation-file implementation.st --timeout 120
python bridge_cli.py apply-data-change --change-operation update --guid DUT_GUID --expected-hash HASH --declaration-file dut.st --timeout 120
python bridge_cli.py index-references
python bridge_cli.py analyze-impact --guid DUT_GUID --expected-hash HASH --change-kind type_layout
python bridge_cli.py lint-control-logic
python bridge_cli.py save-project
python bridge_cli.py add-method --parent-name Main_PRG --method-name M_Test
python bridge_cli.py close-project
python bridge_cli.py exit-ide
python bridge_cli.py stop
python bridge_cli.py request-status --request-id REQUEST_ID
python bridge_cli.py request-status --request-id REQUEST_ID --ack
```

Capabilities:

- `status`: Read bridge session, target project, and CODESYS PID.
- `project-state`: Read the canonical project identity, dirty state, active Application, and bridge binding without modifying the project.
- `probe-capabilities`: Inspect the Automation API members exposed by the current CODESYS version; use this before implementing a new object type or Build path.
- `read-device-tree`: Read the current project tree and probe declaration/implementation read/write capability plus the source-free `ScriptTextListMarker.is_textlist` signal without returning or modifying source text.
- `list-st-objects`: List supported ST objects with declarations, implementations, paths, GUIDs, and hashes.
- `read-st-object`: Read one supported object by exact Application-relative path or GUID.
- `create-st-object`: Create an idempotent PRG, FUNCTION_BLOCK, FUNCTION, or METHOD. A FUNCTION requires `--return-type`; a METHOD requires a method-capable parent.
- `update-st-object`: Replace declaration and/or implementation after verifying `--expected-hash`.
- `delete-st-method`: Delete one `METHOD` selected by GUID or exact path after verifying its freshly read `contentHash`; the CLI and handler both require `--expected-hash`.
- `list-data-objects` / `read-data-object`: Discover or read exact-TypeGuid DUT/GVL candidates with declaration, path, GUID, hash, risks, classification evidence, `writeAuthorized`, authorization scope, and `rejectionCode`. Readability does not imply write authorization.
- `create-data-object` / `update-data-object`: Perform low-level declaration writes only when the transaction or existing object has valid write authorization. ALIAS requires `--base-type`; update always requires `--expected-hash`. An existing SP22 ENUM without authoritative subtype is read-only.
- `save-project`: Save the primary project and report dirty state before and after.
- `build-project`: Save by default, run the fixed CODESYS “check all Application objects” command, rebuild the active Application, and return current-build diagnostics. Diagnostics preserve the compiler-provided `rawDiagnosticText`; object identity uses `objectGuid`/`objectName`, and `objectPath` is resolved independently from the active Application tree by GUID when available.
- `apply-st-change`: Create or update, save, build, re-read, and roll back the change if compilation fails.
- `apply-data-change`: Create or update a data declaration, scan known lexical references, save, check all objects, rebuild, re-read, and restore/delete only the transaction's temporary object if compilation fails.
- `index-references`: Build a bounded, case-insensitive lexical index of declarations, FB instances, function/method/FB calls, DUT type references, and GVL references.
- `analyze-impact`: Verify the target hash and report resolved consumers, ambiguous/dynamic/unresolved references, expected compile impact, and a default-deny delete assessment.
- `lint-control-logic`: Report conservative read-only reviews for state/error/reset structure, action timeout/interlock visibility, alarm reset/latch visibility, command/feedback usage, communication freshness, and scattered BOOL state.
- `add-method`: Legacy compatibility command that adds an empty ST method and saves. New programming workflows must use `apply-st-change` so Build, readback, diagnostics, and rollback remain in one transaction.
- `close-project`: Save dirty changes by default, close the primary project, and stop its bridge Timer. Keep the IDE open.
- `exit-ide`: Save dirty changes by default, close the primary project, write the CLI response, and then call `system.exit(0)` for the matching IDE.
- `stop`: Stop only the bridge Timer.
- `request-status`: Read a durable request state/result by `requestId`. Use `--ack` only after a terminal response has been consumed and audited.

For close or exit, run `status` first and compare its `projectPath` and `codesysPid` with the intended target. Pass `--no-save` only after explicit user instruction.

Every bridge request is bound to the current `projectPath`, CODESYS PID, and bridge `sessionId`. After a timeout or bridge restart, first query the original `requestId`; never resubmit a modification or Build merely because the client did not receive a response. If the original request is definitively terminal without execution and a retry is required, reuse the same `--idempotency-key` and identical request content. The same canonical project, operation, arguments, and key replay the durable result, while a different payload conflicts.

Request states are `queued`, `processing`, `completed`, `failed`, `expired`, and `unknown_after_timeout`. A timeout after the IDE claims a request is not proof of failure: do not retry the modification automatically. Query the returned `requestId` until a terminal response exists, audit it, and then acknowledge it. A queued timeout may be withdrawn atomically; a processing request is never deleted by the client.

Retention is acknowledgement-gated and fail-closed. An unacknowledged durable response never expires automatically. `--ack` atomically publishes a marker bound to the exact response hash, request/status evidence, operation, session, project path, and CODESYS PID; it does not immediately erase the response. The IDE keeps an acknowledged full response for 7 days, keeps its compact tombstone for 30 days, and sweeps at most the oldest 100 acknowledged bundles per persistent one-hour window across bridge restarts. The response payload is deleted last. Missing, malformed, future-dated, or mismatched evidence is preserved for diagnosis, and idempotency records never expire automatically.

Every modifying request also creates one immutable local audit record below `%LOCALAPPDATA%\Codex\codesysskill\audit\bridge\<project-fingerprint>`. Source bodies, diagnostics, errors, and every non-allow-listed string are stored only as SHA-256 plus UTF-8 length; success, failure, save/build evidence, and rollback are retained. Audit preflight failure blocks the handler, post-handler publication failure changes the response to failed with `auditError.operationMayHaveExecuted`, and an idempotent replay must verify the original audit path, hash, project fingerprint, and request fingerprint. This is a cooperative local boundary: `Local\` mutexes coordinate the current Windows session and canonical path spelling, not hostile cross-session/path-alias writers. During the one-time migration from a legacy wrapper/CLI, stop Bridge and do not start the menu script or submit requests concurrently. A hard IDE/process termination between the Automation operation and outcome publication can leave durable processing/idempotency evidence without a complete audit, and `O_EXCL` does not defend against a malicious same-user filesystem process.

## Program Structured Text

Use Application-relative paths such as `Application.Main_PRG` and `Application.FB_Device.M_Reset`. Use GUID selectors when a stable identifier is available.

Apply this sequence:

1. Run `list-st-objects` or `read-st-object` to inspect current source and obtain `contentHash`.
2. Write declaration and implementation into temporary UTF-8 text files outside the project. Do not construct large ST source in shell arguments.
3. For a new object, run `apply-st-change --change-operation create`; for an existing object, run it with `--change-operation update --expected-hash HASH`.
4. Treat the operation as successful only when `build.buildSucceeded` is true and `verifiedObject.contentHash` matches the requested text.
5. Report all compiler warnings. If rollback fails, stop and tell the user the project requires manual inspection.

For a method deletion, read its metadata first, invoke `delete-st-method` with its GUID and `contentHash`, then verify that the same GUID can no longer be read. This command only deletes `METHOD` objects.

The ST commands support only PRG, FUNCTION_BLOCK, FUNCTION, and METHOD. Use the separate data commands for supported DUT/GVL declarations. INTERFACE, PROPERTY, ACTION, LD, FBD, CFC, device configuration, and online operations remain unsupported.

## Program DUT and GVL data

Supported data types are STRUCTURE, ENUMERATION, ALIAS, UNION, and GVL. Enumeration-with-text-list and persistent-variable-list objects are intentionally excluded. Data objects must be direct children of the active Application. DUT identity trusts only the documented `ScriptObject.type` GUID. Existing STRUCTURE, UNION, and ALIAS objects are writable only when that exact DUT GUID is paired with one complete, object-name-bound, unambiguous declaration shape. Existing ENUMERATION objects remain list/read-only: `ScriptTextListMarker.is_textlist = true` proves an unsupported text-list enum, but `false` does not prove a normal enum. Only the synchronous transaction that just called `create_dut(DutType.Enumeration)` may write and verify that new enum; the evidence is not persisted and does not authorize later updates or same-name create requests. Undocumented subtype-like properties are retained only as conflict/rejection evidence. Every readback reports `typeGuid`, subtype candidates, text-list marker evidence, `declarationKind`, `classificationSource`, `writeAuthorized`, authorization scope, conflicts, and `rejectionCode`.

The write boundary follows the documented Automation API contracts for [`ScriptObject.type`](https://content.helpme-codesys.com/en/ScriptingEngine/ScriptObject.html), [`DutType` / `create_dut`](https://content.helpme-codesys.com/en/ScriptingEngine/ScriptIecLanguageObjectContainer.html), and [`ScriptTextListMarker.is_textlist`](https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTextListObject.html). Do not infer an undocumented existing-object subtype from declaration text alone.

Apply this sequence:

1. Run `list-data-objects` or `read-data-object` and retain the exact GUID, path, type, declaration, `contentHash`, `writeAuthorized`, `writeAuthorizationScope`, and `rejectionCode`.
2. Put the full declaration in a UTF-8 file. For ALIAS also pass a simple or qualified IEC `--base-type` such as `DINT` or `Library.TValue`.
3. Use `apply-data-change --change-operation create` or `update --expected-hash HASH`; direct create/update commands do not provide the full save/Build/rollback transaction.
4. Review `impactAnalysis`, `risks`, compiler warnings, `verifiedObject`, and the final hash. ENUM reports numeric-contract risk. GVL reports RETAIN, PERSISTENT, and CONSTANT risk.
5. Treat GVL duplicate names case-insensitively. Reject `AT %` absolute-address declarations; never use this feature to modify I/O mapping.
6. On failure, require `rolledBack: true`, `rollbackBuild.buildSucceeded: true`, a clean project, and a re-read matching the pre-change hash.

There is no DUT/GVL delete command. Use `analyze-impact` before any proposed interface, enum, GVL, rename, or delete change, but do not treat a lexical “no known references” result as authorization to delete a business object.

## Analyze references and control logic

Reference analysis is read-only and bounded. The default index budget is 2,000 objects, 4 MiB source, 500,000 tokens, 100,000 references, and 7.5 seconds, with a hard duration ceiling of 10 seconds; CLI limit options may only lower hard limits except duration may be explicitly raised up to that ceiling.

The index strips nested comments, strings with IEC `$` escapes, and pragmas while preserving source positions. Matching is IEC case-insensitive. It carries the data classifier's independent `writeAuthorized` and `rejectionCode` fields. An exact DUT GUID with an enum-shaped declaration remains `subtypeVerified: false` and `classificationSource: declaration_shape_read_only` even when `is_textlist` is readable and false; read-only reference recognition never grants write capability. Ambiguous project symbols, library/external calls, conditional compilation, pointers/references/interfaces, read failures, or a reached limit set `coverage.complete: false`; they are retained rather than guessed. A single CODESYS Automation API call cannot be preempted, but its return is followed immediately by the deadline check. This is lexical evidence, not compiler binding, runtime reachability, or proof of safe deletion.

`lint-control-logic` emits only heuristic `review` findings and never edits safety logic. Confirm every finding against the process, I/O map, state model, interlocks, alarms, and communications contract before acting.

## Back up and restore a project

Use the guarded CLI, not direct file-copy helpers. Keep backup, emergency, and state roots outside the project directory.

```powershell
python scripts/project_guard.py register-test-project "C:\path\Project.project"
python scripts/project_guard.py deny-project "C:\path\Production.project"
python scripts/project_guard.py register-detached-source "D:\detached\Project.project" --project "C:\path\Project.project" --expected-sha256 SHA256
python scripts/project_guard.py import-backup "D:\detached\Project.project" --project "C:\path\Project.project" --backup-root "D:\codesys-backups" --expected-sha256 SHA256 --backup-id BASELINE_ID
python scripts/project_guard.py backup "C:\path\Project.project" --backup-root "D:\codesys-backups" --codesys-pid PID --dirty-policy abort
python scripts/project_guard.py verify-backup "D:\codesys-backups\BACKUP_ID"
python scripts/project_guard.py restore-plan "D:\codesys-backups\BACKUP_ID" --project "C:\path\Project.project" --dirty-policy discard
python scripts/project_guard.py restore "D:\codesys-backups\BACKUP_ID" --project "C:\path\Project.project" --emergency-root "D:\codesys-emergency" --dirty-policy discard
```

`register-test-project` applies only to the exact canonical path. A denied path always wins over test registration. Authorization policy always comes from the fixed default policy root; `--state-root` selects operation journals/audits only and cannot replace test/deny/source authorization. A detached import requires two explicit registrations: the exact test target and the exact snapshot path bound to that target and SHA-256. An unregistered source is rejected lexically before it is resolved or read; registration also rejects canonical, symlink/junction, and hardlink aliases of denied paths before hashing content. `import-backup` then requires the same pin and filename, only copies the detached source, marks dirty/save provenance unknown and `autoRestoreEligible: false`, and never reads or writes the target project content. Restoring an imported manifest rechecks that source authorization is still present and requires `sourceKind: detached_project_file` plus equal detached/source/backup/general content hashes.

Non-test restore requires explicit user authorization and the single-use, finite-lived challenge returned by `restore-plan`; the challenge binds project path, backup/manifest hashes, current project hash, and dirty policy. Restore refuses to replace while the exact bridge is running, a modifying request is pending, a matching CODESYS project window or `.~u` lock exists, an exclusive file probe fails, or the current hash changed. It repeats the full gate immediately before replacement. Backup IDs never overwrite an existing filesystem entry, including a broken link. Backup publication snapshots and rechecks the real root, fingerprint bucket, and temporary directory identities; replacement by a junction fails closed, and cleanup never follows an unverified alias. Verification rejects raw manifest/root/bucket/backup-directory reparse entries and project-file siblings that are symlinks, reparse points, or hardlinks to the live target. If a detached backup publishes but audit writing fails, the journal records `backup_published_audit_failed`; retry the identical import to recover idempotently.

File replacement returns `file_restored_needs_ide_verification`, not a completed recovery. Reopen the project, manually start the bridge, and run:

```powershell
python scripts/project_guard.py verify-restore "D:\codesys-backups\BACKUP_ID" --project "C:\path\Project.project" --codesys-pid PID
```

The guard creates a pre-restore emergency snapshot and immutable redacted audit records. It acquires a project-local, hashed, finite-lived maintenance capability backed by an OS process lock and heartbeat; the Dispatcher rejects every non-owner mutation before idempotency or handler execution, and treats newly allow-listed commands as exclusive unless explicitly classified read-only. Final restore and emergency rollback both use the same checked replacement callback. The destination remains open with write sharing denied from its final hash through `ReplaceFileW`; source and destination hashes are both checked immediately before replacement. Guard results report `maintenanceLeaseEnforced: true`.

This is a cooperative local capability, not protection against a hostile process that can read request files or continuously race checks using DELETE-only handles. Root/bucket/temp reparse state and file identity are checked repeatedly, so cooperative path replacement fails closed. On Windows, `ReplaceFileW` still requires the verified source handle to close immediately before a final path hash; directory metadata flush and that tiny post-check source-name window cannot be proven portably. POSIX `flock` is advisory. Results therefore still report `durabilityVerified: false`. Keep the backup on reliable storage and do not swap junction targets or edit temporary files during maintenance.

## Extend handlers

Add Python 2/IronPython-compatible handlers under `.codesys-bridge\handlers`:

```python
def run(project, args):
    return {"ok": True}
```

Add every command to `ALLOWED_HANDLERS` and the CLI choices. Never execute a path supplied by a request. Keep callbacks short; do not poll, sleep, or run a permanent loop on the IDE thread.

## Verify

- Run Python syntax checks for every bundled script.
- Run `python -m unittest discover -s tests -v` with a real CPython interpreter.
- Confirm installer dry-run and repeat installation are deterministic.
- Verify opening an already open project returns `already_open` and does not create another IDE.
- Use mock projects to verify save-by-default and explicit no-save lifecycle behavior without closing the user's IDE during skill tests.
- After a manual bridge restart, verify two read-only commands succeed, `projectDirty` remains unchanged, and the UI stays responsive.
- Use only `testPRG/CodesysTestPRG.project` for integration tests. Prefix temporary objects with `CodexTest_`, back up the project first, restore it afterward, and never test against `git6-8-1/HCPPLC_Robot_5_30.project`.
- Verify create/read/update/build and an intentional syntax failure with successful rollback in the test project.
- Verify create/read/reopen/build for all five data kinds, but update and rollback only for `writeAuthorized: true` objects. On SP22, verify that an existing ENUM remains readable but rejects update and a repeat create under a new idempotency key, while replay of the identical Dispatcher idempotency key returns the original result. Verify `is_textlist: true` rejection, stale hashes, GVL duplicate/absolute-address rejection, reference-bearing FB compilation, failed field/type update rollback, save/reopen persistence, and risk flags.
- Verify the reference index finds the test consumer, reports incomplete coverage for ambiguity/dynamic/unresolved calls, respects lowered limits, keeps dirty state unchanged, and never authorizes business deletion.
- Verify deletion only against a temporary `CodexTest_` method, using its GUID and hash, then verify it is absent and the project is saved.
- Test actual close or exit only when the user explicitly requests that action.
- Verify `request-status` preserves a terminal response until `--ack`, and that a processing timeout remains `unknown_after_timeout` rather than being retried.
- Exercise backup/restore only through `project_guard.py`; after restore, verify the exact SHA-256, reopen, manually restart the bridge, and Build the restored test project.

## Files

- `scripts/codesys_project.py`: Discover, cache, and open a project without duplicate IDE instances.
- `scripts/install_bridge.py`: Transactionally install or update the bridge, schema-2 bundle manifest, and validating ScriptDir wrapper under the per-project ready mutex.
- `scripts/bridge/bridge_entry.py`: Register the durable Timer request pump and finish close/exit actions; Automation API handlers run synchronously on the IDE thread.
- `scripts/bridge/bridge_dispatcher.py`: Dispatch only allow-listed commands.
- `scripts/bridge/bridge_cli.py`: Submit status, read, edit, close, exit, and stop requests.
- `scripts/project_store.py`: Create, import, and verify stable external snapshots, manifests, restore challenges, emergency copies, and redacted audit records. Treat it as an internal storage layer; restore requires caller-supplied quiescence and checked-replacement callbacks.
- `scripts/project_guard.py`: Enforce exact project/session/PID binding, test-only detached imports, maintenance locking, policy, quiescence gates, checked restore/rollback, and post-restore Build verification.
- `scripts/bridge/handlers/`: Implement device-tree, ST-object operations including method deletion, close-project, and exit-IDE behavior.
- `scripts/bridge/handlers/st_common.py`: Provide object discovery, text access, hashing, validation, and version-compatible POU creation.
- `scripts/bridge/handlers/st_objects.py`: List, read, create, update, and delete supported ST objects; deletion is restricted to methods.
- `scripts/bridge/handlers/build_project.py`: Build the active Application and collect compiler diagnostics.
- `scripts/bridge/handlers/project_state.py`: Report canonical project identity, dirty state, and active Application for guarded maintenance workflows.
- `scripts/bridge/handlers/probe_capabilities.py`: Inspect version-specific Automation API and runtime capabilities without modifying the project.
- `scripts/bridge/handlers/apply_st_change.py`: Save, build, verify, and roll back one ST change.
- `scripts/bridge/handlers/data_common.py` and `data_objects.py`: Discover, validate, hash, read, create, and update supported DUT/GVL declarations.
- `scripts/bridge/handlers/apply_data_change.py`: Scan impact, save, build, verify, and roll back one data-object transaction.
- `scripts/bridge/handlers/st_lexer.py`, `reference_index.py`, and `reference_analysis.py`: Provide bounded lexical indexing, impact reports, and read-only industrial ST reviews.
- `tests/test_st_objects.py`: Exercise ST operations against deterministic mock CODESYS objects.
- `tests/test_data_objects.py`, `tests/test_st_lexer.py`, and `tests/test_reference_analysis.py`: Exercise data transactions, lexical masking/limits, impact analysis, and static review rules.
- `tests/test_bridge_protocol.py` and `tests/test_build_audit_state.py`: Verify durable request states, idempotency, binding, timeout semantics, and Build provenance.
- `tests/test_project_store.py` and `tests/test_project_guard.py`: Verify external and detached snapshots, policy/challenges, maintenance leases, quiescence requirements, checked restore/rollback, and guarded orchestration.
- `docs/V1.1-A_VALIDATION.md`: Record evidence and remaining acceptance work from the real offline CODESYS IDE.
- `docs/V1.2-V1.3_VALIDATION.md`: Record real DUT/GVL, reference-analysis, rollback, reopen, and baseline-restore evidence.
