- tollbooth-dpyc 0.140.0 → 0.141.0, with the `telemetry` extra enabled
  (`tollbooth-dpyc[nostr,telemetry]==0.141.0`). Optional `[telemetry]` records
  request-driven OpenTelemetry metrics in process; `service_status` publishes
  `telemetry_version` 1 and a compact `telemetry` snapshot. Hooks no-op when
  the extra is absent. This server installs the extra so that snapshot is live.
