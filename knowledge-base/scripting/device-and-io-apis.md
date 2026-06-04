# Device and I-O APIs

## Purpose
Summarize the official device-object, device-parameter, connector, and mapping surfaces relevant to project inspection and hardware diagnostics.

## Official Sources
- https://content.helpme-codesys.com/en/ScriptingEngine/idx-codesys_scripting.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptDeviceObject.html
- https://content.helpme-codesys.com/en/ScriptingEngine/ScriptDeviceParameters.html

## Key Object Families

### `ScriptDeviceObject`
- Project-tree object for devices and modules.
- Relevant as the anchor for topology export and parameter inspection.
- Should be treated as the bridge from generic tree walk output to hardware-aware summaries.

### `ScriptDeviceConnectorSet`
- Read-only list of connectors attached to a device.
- Supports `by_id(id)` lookup.
- Useful for walking parent/child connector relationships and identifying module slots or bus couplings.

### `ScriptConnector` / `ScriptDeviceConnector`
- Exposes connector-level metadata.
- Relevant properties include connector identifiers, mapping behavior, and driver information.
- `io_always_mapping` is useful for detecting forced mapping behavior even when IEC code does not reference the I/O.

### `ScriptDeviceParameterSet`
- Read-only parameter collection owned by a device, connector, or explicit connector object.
- Supports `get_device_object()` and `by_id(id)`.
- Forms the basis for parameter export and targeted parameter lookup.

### `ScriptMappableDeviceParameterSet`
- Extension interface for parameter sets returned by `ScriptDeviceObject.device_parameters()`.
- Exposes `io_always_mapping` for parameters not tied to a connector subtree.

### `ScriptDeviceParameter`
- Individual parameter node in the device parameter tree.
- Relevant for id-based export, metadata reads, range or enumeration inspection, and future safe parameter writes.

## Capability Clusters

### Topology
- Device tree export
- Connector listing
- Child module and slot inspection
- Hardware-oriented marker enrichment on top of the generic project tree walk

### Parameter Inspection
- Enumerate parameter sets for a device
- Read parameter ids and metadata
- Export parameter trees in a JSON-friendly format
- Future safe-write workflows must remain opt-in

### I-O Mapping
- Detect mappable device parameter sets
- Detect always-mapped connectors or parameter groups
- Export I/O-related nodes for review before attempting changes

## Skill Implications
- Existing `analyze_project_tree.py` output should remain the generic baseline.
- Device-aware workflows should build on top of that baseline instead of replacing it.
- Scripts should report explicit capability status when a project exposes no compatible device parameter surface.

## Validation Direction
- First validation target is `PLCPrgDemo\\RobotTest.project`.
- Acceptance for early phases: emit topology and capability summaries without crashing, even if some device-specific subtrees are absent.
