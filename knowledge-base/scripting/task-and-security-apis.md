# Task and Security APIs

## Purpose
Capture the official task-configuration and permission-management surfaces that the current skill does not yet expose.

## Official Sources
- https://content.helpme-codesys.com/en/ScriptingEngine/idx-codesys_scripting.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptTaskConfigObject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptUserManagement.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptDeviceUserManagement.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptDeviceRepository.html

## Task Configuration

### `ScriptTaskConfigObject`
- Version added in the docs: `3.5.10.0`
- Marks task-configuration objects with `is_task_configuration`
- Can create tasks with `create_task(name)`

### `ScriptTaskObject`
- Relevant fields:
  - `name`
  - `kind_of_task`
  - `event_pou_guid`
  - `priority`
  - `interval`
  - `parent_synchron_task`
  - `pous`

### `ScriptWatchdog`
- Relevant fields:
  - `enabled`
  - `time`
  - `time_unit`
  - `sensitivity`

## Project Security

### `ScriptUserManagement`
- Supports permission availability checks with `check_available(type)`
- Exposes permission handles such as:
  - `get_user_management_permission()`
  - `get_command_permission(commandguid)`
- Permission models include object, command, and factory permission handling.

### Permission enums
- `ObjectPermissionKind`
- `PermissionState`

## Device Security

### `ScriptDeviceUserManagement`
- Binds to a `ScriptOnlineDevice`
- Exposes:
  - `users`
  - `groups`
  - `reload_from_program()`
  - `store_to_project()`
  - `upload()`
  - `download()`
  - XML `load(...)` and `save(...)`

### Device-user flags
- Includes create, delete, edit, add-member, remove-member, edit-rights, owner, password, and name-editability flags.
- Important safety detail: device-user modifications can exist offline until explicitly stored or downloaded.

## Repository-Security Adjacent Surface

### `ScriptDeviceRepository`
- Not a permission API, but highly relevant to installation compatibility and device-description management.
- Useful fields and methods:
  - `sources`
  - `import_device(...)`
  - `remove_vendor_description(...)`
  - `save_device_cache()`
  - `rebuild_device_cache()`

## Skill Implications
- Task export is a strong read-only Phase 2 candidate.
- Project permission export should be read-only first.
- Device-user modification must be guarded by explicit action arguments and staged carefully because it can affect real devices and project state.
- Device-repository mutations should follow the same opt-in rule.

## Validation Direction
- Phase 2 should begin with task export and read-only permission/user listing.
- Any device-user or repository mutation should come only after capability probing and explicit user confirmation.
