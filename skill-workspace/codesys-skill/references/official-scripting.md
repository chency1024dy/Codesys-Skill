# Official Scripting Reference

Use ScriptEngine object families rather than direct binary project editing.

Core families:

- `projects`: open, save, save-as, archive, close, and access `projects.primary`.
- `system`: access message memory, UI helpers, progress helpers, and script output.
- `ScriptProject`: traverse objects and persist copies or archives.
- `ScriptApplication`: run `build`, `rebuild`, `clean`, `clean-build`, and `generate-code` style workflows.
- `ScriptTextualObject` and `ScriptTextDocument`: read or replace declaration and implementation text.
- `online`: create online application/device handles, scan gateways and targets, manage credentials, and control PLC runtime sessions.
- `ScriptDeviceObject`, `ScriptDeviceConnectorSet`, and `ScriptDeviceParameterSet`: inspect hardware topology, connectors, parameters, and I/O mapping-related metadata.
- `librarymanager` and `ScriptLibManObject`: inspect repositories, references, managed libraries, and placeholders before build failures surface.
- `ScriptProjects` and `ScriptProject`: create projects, open archives, compare projects, import/export PLCopenXML or native objects, export docs, and generate runtime files.
- `ScriptTaskConfigObject`: inspect or create task configurations, tasks, watchdog settings, and task-to-POU bindings.
- `ScriptUserManagement` and `ScriptDeviceUserManagement`: inspect permissions, project users, device users, and security-related capability flags.
- `device_repository`: inspect repository sources and device-description compatibility.

Task and security workflow scripts:

- `export_task_configuration.py`: read task configuration, task metadata, and watchdog fields when exposed by the profile.
- `export_project_permissions.py`: read project permission handles and availability without mutating the project.
- `export_project_users.py`: list project users and groups when user-management APIs are available.
- `manage_device_users.py`: list device users by default; require explicit `--action ... --confirm` for mutating device-user operations.

Workflow guidance:

- Prefer `projects` and read-only tree traversal first.
- Add `online` workflows only behind explicit action arguments for login, start, stop, write, or force operations.
- Treat device parameters, user management, and repository mutation as opt-in workflows with capability probing before use.
- Keep task, permission, and user exports read-only unless a user explicitly asks for a mutation workflow.
- Treat compare, export, and documentation APIs as safer early additions than import or online mutation.

Safety rules:

- Close opened validation projects with no-save semantics when running read-only automation.
- Save edits only to an archive-backed copy.
- Probe method availability before using APIs with version gates.
- Treat PLCopenXML as useful for inspection and transfer, but not as fully lossless for all project metadata.
