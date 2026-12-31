# parse_normalize.py — Preprocessing Reference

All preprocessing applied to raw Kubernetes/OpenShift Event YAML before downstream pipeline steps.

---

## 1. YAML null → empty string (`_safe_str`)

**Problem:** YAML `null` becomes Python `None`. `str(None)` produces literal string `"None"` which poisons text fields, TF-IDF, and Drain3 template mining.

**Fix:** Every string field extraction passes through `_safe_str(val)` — returns `""` for `None`, `str(val)` otherwise.

**Affected fields:** message, eventTime, action, type, reason, reportingComponent, reportingInstance, all generic fields.

---

## 2. managedFields stripping

**Problem:** Every real K8s Event carries `metadata.managedFields` — a large array of field-manager tracking entries (often 20-50 lines per event). Not relevant for chronology, wastes memory when loading thousands of events.

**Fix:** `metadata.managedFields` is popped from raw event dict before field extraction in `run()`.

---

## 3. reportingComponent ↔ reportingController aliasing

**Problem:** Two different field names across API versions:
- `core/v1`: `reportingComponent`
- `events.k8s.io/v1`: `reportingController`

Both identify which controller created the event (e.g. `default-scheduler`, `node-controller`).

**Fix:** Extraction tries `reportingComponent` first, falls back to `reportingController`. Output field always named `reportingComponent`.

---

## 4. Empty source dict normalisation

**Problem:** Some events have `source: {}` (empty dict, not null). This is truthy in Python, so `raw.get("source") or raw.get("deprecatedSource")` returns the empty dict.

**Fix:** `_normalise_source()` handles empty dicts by extracting `.get("component", "")` and `.get("host", "")`, producing `{"component": "", "host": ""}` — consistent with the null-source case.

---

## 5. Events without reason field

**Problem:** Some real events (e.g. `bootstrap-finished`) have `kind: Event` but no `reason` field. The heuristic filter `_is_event_object()` checks `involvedObject + reason` — these events pass because the primary check is `kind == "Event"`.

**Fix:** Docstring clarified. The `reason` field extraction uses `_safe_str(raw.get("reason") or "")` → empty string for missing/null reason.

---

## 6. Timestamp fallback chain

**Problem:** Real events mix timestamp fields unpredictably:
- `eventTime: null` + `firstTimestamp: null` → only `metadata.creationTimestamp` available
- `eventTime` set but `firstTimestamp: null`
- `lastTimestamp: null` but `series.lastObservedTime` set

**Fix:** Priority chain for firstTimestamp:
`firstTimestamp → deprecatedFirstTimestamp → eventTime → metadata.creationTimestamp`

Priority chain for lastTimestamp:
`lastTimestamp → deprecatedLastTimestamp → eventTime → firstTimestamp → deprecatedFirstTimestamp`
Then `series.lastObservedTime` is compared and used if more recent.

---

## 7. Multi-document EventList handling

**Problem:** Real must-gather output produces files with multiple `---`-separated YAML documents, each an `EventList` wrapper.

**Fix:** `yaml.safe_load_all()` iterates all documents. Each document is checked for `kind: EventList` / `kind: List` and unwrapped via `.items[]`. Non-event objects silently skipped.

---

## 8. Glob pattern input resolution

**Problem:** Must-gather directory structures have events spread across namespaces:
`must-gather/*/namespaces/*/core/events.yaml`

**Fix:** `_resolve_input_paths()` supports glob patterns in both `pipeline.input_file` (single) and `pipeline.input_files` (list). Results deduplicated by resolved path.

---

## 9. involvedObject ↔ regarding aliasing

**Problem:** Two API versions use different field names for the same concept:
- `core/v1`: `involvedObject`
- `events.k8s.io/v1`: `regarding`

**Fix:** Extraction tries `involvedObject` first, falls back to `regarding`. Output always keyed as `involvedObject`. Sub-fields normalised with defaults.

---

## 10. message ↔ note aliasing

**Problem:** Same as above:
- `core/v1`: `message`
- `events.k8s.io/v1`: `note`

**Fix:** Extraction tries `message` first, falls back to `note`. Multiline YAML block scalars (`|+`) parse as regular strings.

---

## 11. source ↔ deprecatedSource aliasing

**Problem:**
- `core/v1`: `source`
- `events.k8s.io/v1`: `deprecatedSource`

**Fix:** Tries `source` first, falls back to `deprecatedSource`. Normalised to `{"component": "", "host": ""}`.

---

## 12. count resolution across API versions

**Problem:** Count field varies:
- `series.count` (events.k8s.io/v1 recurring)
- `count` (core/v1)
- `deprecatedCount` (events.k8s.io/v1)
- Missing entirely

**Fix:** Priority: `series.count → count → deprecatedCount → 1` (default).

---

## Fields Extracted

| Field | Source(s) | Default |
|---|---|---|
| namespace | metadata.namespace / involvedObject.namespace / regarding.namespace | `""` |
| type | type | `""` |
| reason | reason | `""` |
| message | message / note | `""` |
| count | series.count / count / deprecatedCount | `1` |
| involvedObject | involvedObject / regarding | `{kind:"", name:"", ...}` |
| related | related | `{kind:"", name:"", ...}` |
| source | source / deprecatedSource | `{component:"", host:""}` |
| series | series | `{count:0, lastObservedTime:""}` |
| firstTimestamp | firstTimestamp / deprecatedFirstTimestamp / eventTime / metadata.creationTimestamp | `""` |
| lastTimestamp | lastTimestamp / deprecatedLastTimestamp / eventTime + series.lastObservedTime | `""` |
| eventTime | eventTime | `""` |
| action | action | `""` |
| reportingComponent | reportingComponent / reportingController | `""` |
| reportingInstance | reportingInstance | `""` |
| _kind | kind | `"Event"` |
| _apiVersion | apiVersion | `""` |
| _name | metadata.name | `""` |
| _source_file | (injected by pipeline) | — |
