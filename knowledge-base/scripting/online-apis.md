# Online APIs

## Purpose
Capture the official CODESYS online automation surface that can expand `codesys-skill` beyond offline analysis.

## Official Sources
- https://content.helpme-codesys.com/en/ScriptingEngine/idx-codesys_scripting.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptOnline.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptProject.html

## Key Object Families

### `online`
- Top-level ScriptEngine entry point for online workflows.
- Factory-style entry methods include creation of online application and online device handles.
- Supports credential helpers, gateway enumeration, gateway driver enumeration, and certificate trust registration.

### `ScriptOnlineApplication`
- Session lifecycle: `login()`, `logout()`, `is_logged_in`
- Runtime control: `start()`, `stop()`
- State inspection: `application_state`, `operation_state`
- Release/transfer related operations: `create_boot_application()`, `source_download()`

### `ScriptOnlineDevice`
- Device-scoped online handle used to bridge project-side device objects and reachable PLC targets.
- Expected relevance: target identity, device connection state, file transfer, and access to device-side management features.

### `ScriptOnlineManager`
- Used in the official scripting surface to coordinate online handles and scans.
- Practical relevance: creating project-to-target online sessions and controlling gateway-mediated lookups.

## Capability Clusters

### Discovery
- Enumerate gateways
- Enumerate gateway drivers
- Scan visible targets
- Build read-only connectivity summaries before any mutation

### Session Control
- Log in to an application
- Log out
- Start the PLC application
- Stop the PLC application
- Reset or recover depending on the profile-exposed API

### Data Access
- Read online values
- Write prepared values
- Force and unforce variables
- Use read-only probing as the default behavior for first-pass diagnostics

### Security and Credentials
- Set default credentials
- Set target-specific credentials
- Clear credentials
- Register trusted certificates
- Unregister trusted certificates

## Skill Implications
- Online workflows should start with discovery and capability probing, not with mutation.
- Every mutating online workflow should require an explicit action argument such as `login`, `start`, `stop`, `write`, or `force`.
- Capability summaries should distinguish:
  - API unavailable in this profile
  - API available but no target found
  - Target found but not authenticated
  - Action executed

## Validation Direction
- First validation target is HCPWorks3 under `--noUI`.
- Initial success criterion is graceful enumeration or explicit capability reporting, even if no PLC is reachable.
