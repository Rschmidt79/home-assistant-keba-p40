# Unreleased

- New button "Create current limit profile" (disabled by default): on a charger that
  answers 404 for the baseline profile, it creates the all-day profile the current
  limit edits, at the charger's maximum but at most 16 A. A charger that can deliver
  more is therefore limited to 16 A. It refuses if any charge point maximum profile
  already exists. Not verified on a P40 Pro or with an OCPP backend (#7).
- The login error now names the `admin` username and the password of the charger's
  local web page instead of "KEBA credentials" (#6).

# 0.2.8

- New diagnostic sensor "Error code": decodes `errorCode` from the wallbox REST
  response into a named error (ground failure, high temperature, overcurrent, ...)
  with location, severity and the raw code as attributes. Layout and names follow
  KEBA's Modbus TCP Programmers Guide V1.04 (register 1006). Codes that do not fit
  the documented layout are shown as "Unknown error", never guessed.
- New button "Pause charging" (disabled by default, experimental): writes 0 A to
  the same baseline profile the current limit uses. Resume by setting the current
  limit to 6-16 A. Verified once on the reference charger: see CONTROLS.md.
- The wallbox omits `errorCode` while healthy; a known non-error state without
  the field is reported as "No error".
- A 0 A baseline profile is now shown as 0 on the current limit instead of making
  the entity unavailable, so a paused charger can be resumed from Home Assistant.

# 0.2.7

- The username field defaults to `admin`, the REST username of the reference P40.
- README: Marketplace (HA 2026.11) instead of only HACS; Core PR #173179 was closed.
- README: state that the reference P40 logs in with the username `admin`.
- Config flow keeps host, port, username and fingerprint after an error (the
  password is never echoed) and trims whitespace around the username.
- New `access_denied` error when login succeeds but the account may not read the
  REST API, instead of the same message as wrong credentials.
- Debug logging (`custom_components.keba_p40.api`) of request method, path, HTTP
  status and timing. Credentials, tokens and bodies are never logged.

# 0.2.6

- The "Session token ID" sensor is now disabled by default, because RFID tag IDs
  authorize charging and as a state end up in history, the logbook and the recorder
  database. New installs must enable it in the entity settings; existing entities
  keep their current enabled/disabled state.
- README: HACS search for "KEBA KeContact P40" first, custom repository as fallback.

# 0.2.5

- Preserve the complete production stability fixes when updating through HACS.
- Accept supported current profiles with a past validFrom and null phase count;
  restore a numeric current-limit entity by avoiding NumberEntity.value collision.
- Retain per-action control receipts, uncertain outcomes and fresh physical feedback;
  never replay an ambiguous control POST.
- Use fresh connections for wallbox controls and prevent stale polling from hiding
  a current-limit acknowledgement.
- Publish passive meter observation freshness even when the meter value is unchanged.
- Keep existing entity IDs, device identity, config entries and control enablement.
  Add one control-result diagnostic sensor; controls remain disabled for new installs.

Automated regression tests run on Home Assistant 2026.9.4; the equivalent driver
code has been exercised on the reference installation running 2026.10.1.

Update while the charger is idle, with a Home Assistant backup, then fully restart
Home Assistant. Integration reload alone does not reliably replace imported Python
modules. Do not remove/re-add the integration. Local charging-controller scripts,
templates and dashboards are separate and are not installed or replaced by this release.
A downgrade to public 0.2.4 loses these fixes; restore the complete pre-update backup
instead if rollback is needed. Climate/preconditioning changes are not included.

# 0.2.4

- Add a read-only session token ID sensor for RFID-based automation, with session
  identity and active/historical attributes. Preserve chip ID case and leading zeros.
- Reject invalid/missing chip values and redact chip IDs from diagnostics.
- Treat malformed session closure data as inactive for chip bindings.
- No automatic vehicle mapping, charger authorization or control changes.

# 0.2.3

- Improve installation and feature documentation and repository discoverability.
- Include a neutral local integration icon and enable all HACS checks.
- No changes to charger requests, entity IDs or control behavior.

# Changelog

## 0.2.2

- First public HACS release with anonymized/synthetic public test fixtures.
- Preserve the existing 32 monitoring unique IDs and four disabled controls.
- Add scoped, idempotent removal of 25 known legacy registry identifiers after
  successful registration of all current monitoring entities.
- Import DOMAIN explicitly; a cleanup failure cannot disable monitoring.
- Include old config-entry migration for implicit admin and option consolidation.
- Include a pytest/ruff/hassfest/HACS CI workflow. No live charger test is run.

Controls remain physically unverified. Session-preserving pause/resume and phase
switching remain unimplemented. Back up HA and update old entity references before
upgrading.

## 0.2.1 (local package)

- Fix missing username on old config entries; preserve data, identity and credentials.

## 0.2.0 (local package)

- 32 monitoring entities, four disabled controls, documented response validation.
