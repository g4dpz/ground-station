# Design Document: AO-73 Telemetry Decoder

## Overview

This design adds end-to-end AO-73 (FUNcube-1) telemetry decoding to the Ground Station application. The work spans three layers of the existing architecture:

1. **Deframer layer** — Add AO-40 FEC deframing to the BPSK decoder's GNU Radio flowgraph so the `ao40_fec_deframer` from gr-satellites can extract 256-byte frames from the DBPSK bitstream.
2. **Configuration layer** — Fix the `SatelliteConfigService._map_framing()` mapping and extend `DecoderConfigService._detect_framing()` so AO-73 is automatically configured with the correct framing, baudrate, and differential mode.
3. **Parsing & display layer** — Introduce a `FUNcubeParser` that decodes 256-byte housekeeping frames into engineering values, register it in `TelemetryParser`, and route AO-40 FEC frames through a new `"ao40_fec"` protocol path that bypasses AX.25/CSP/CCSDS header parsing.

The frontend already renders any parser output that follows the `{values: {…}, raw_fields: {…}}` convention (see `TelemetryValuesTab`), so no new React components are needed — only ensuring the backend emits the right shape.

### Key Design Decisions

- **Reuse the batched flowgraph pattern.** `BPSKFlowgraph._process_buffer()` already creates a fresh `gr.top_block` per batch with pluggable deframers (AX.25, CCSDS RS). Adding `ao40_fec` follows the same `if/elif` branch pattern used by FSK and BPSK decoders.
- **New protocol hint `"ao40_fec"`.** AO-40 FEC frames are neither AX.25 nor CCSDS TM Space Packets. A dedicated protocol path in `TelemetryParser.parse()` avoids false-positive header parsing and routes directly to the satellite-specific parser.
- **No HDLC wrapping for AO-40 FEC.** The `BPSKMessageHandler` currently wraps AX.25 frames with `0x7E` flags. AO-40 FEC frames are raw payloads (like DOKA), so the handler must pass them through unwrapped.
- **Layout-driven FUNcube parser.** Following the `GeoscanParser` pattern, the new `FUNcubeParser` uses a declarative field layout with offset, type, scale, bias, and unit — making it easy to update from the FUNcube AMSAT-UK telemetry specification.

## Architecture

```mermaid
flowchart TB
    subgraph BPSK["BPSKFlowgraph._process_buffer()"]
        SRC[vector_source_c] --> DEMOD[bpsk_demodulator]
        DEMOD --> AX25[ax25_deframer]
        DEMOD --> DOKA[ccsds_rs_deframer]
        DEMOD --> AO40[ao40_fec_deframer]
    end

    AX25 -->|"out" PDU| MH[BPSKMessageHandler]
    DOKA -->|"out" PDU| MH
    AO40 -->|"out" PDU| MH

    MH -->|"framing=ax25: wrap HDLC"| CB[_on_packet_decoded]
    MH -->|"framing=doka: raw bytes"| CB
    MH -->|"framing=ao40_fec: raw bytes"| CB

    CB --> BD[BaseDecoder._on_packet_decoded]
    BD -->|"protocol_hint=ao40_fec"| TP[TelemetryParser.parse]

    TP -->|"ao40_fec path"| FP[FUNcubeParser.parse]
    FP -->|"{values, raw_fields}"| UI[Frontend TelemetryValuesTab]

    subgraph Config["Configuration Resolution"]
        SCS[SatelliteConfigService._map_framing] -->|"'AO-40 FEC' → 'ao40_fec'"| DCS[DecoderConfigService]
        DCS -->|"NORAD 39444 → 1200bd, ao40_fec, diff=true"| BPSK
        DDF[_detect_framing] -->|"'AO-40'/'FUNCUBE' → 'ao40_fec'"| DCS
    end
```

### Data Flow Summary

1. SDR IQ samples → `BPSKDecoder.run()` → frequency translate → decimate → `BPSKFlowgraph.process_samples()`
2. Flowgraph batch: `bpsk_demodulator` → `ao40_fec_deframer` → PDU message → `BPSKMessageHandler.handle_msg()`
3. Handler forwards raw bytes (no HDLC wrap) → `BaseDecoder._on_packet_decoded()`
4. `_get_payload_protocol()` returns `"ao40_fec"` → `TelemetryParser.parse(protocol_hint="ao40_fec")`
5. New `ao40_fec` branch in parser: skip header parsing, look up satellite-specific parser by `sat_hint`
6. `FUNcubeParser.parse(payload)` → `{values: {field: {value, unit}}, raw_fields: {…}}`
7. Result flows to frontend via WebSocket → `TelemetryValuesTab` renders values + units

## Components and Interfaces

### 1. BPSKFlowgraph (modified)

**File:** `backend/demodulators/bpskdecoder.py`

**Changes to `_process_buffer()`:**
- Add `elif self.framing == "ao40_fec":` branch that instantiates `ao40_fec_deframer` from `satellites.components.deframers.ao40_fec_deframer`
- Pass `options` namespace (same as existing deframers)
- Set `frame_info = "AO40_FEC"` for the batch log line
- Connect: `source → demod → deframer`, `deframer "out" → msg_handler "in"`

**New import:**
```python
from satellites.components.deframers.ao40_fec_deframer import ao40_fec_deframer
```

### 2. BPSKMessageHandler (modified)

**File:** `backend/demodulators/bpskdecoder.py`

**Changes to `handle_msg()`:**
- Current logic: wrap with HDLC flags only when `self.framing == "ax25"`; pass raw for `doka`.
- Add `ao40_fec` to the set of framings that pass raw bytes (no HDLC wrap, no callsign parsing).
- Effectively: `if self.framing == "ax25": ... else: out_bytes = packet_data` — the existing `else` branch already handles this correctly since only `ax25` gets HDLC wrapping.

### 3. BaseDecoder._get_payload_protocol (modified)

**File:** `backend/demodulators/basedecoder.py`

**Changes:**
- Add `elif self.framing == "ao40_fec": return "ao40_fec"` to the framing-to-protocol mapping.

### 4. SatelliteConfigService._map_framing (modified)

**File:** `backend/satconfig/config.py`

**Changes to the `mapping` dict:**
- `"AO-40 FEC": "ao40_fec"` (was `"ax25"`)
- `"AO-40 FEC short": "ao40_fec_short"` (was `"ax25"`)

### 5. DecoderConfigService._detect_framing (modified)

**File:** `backend/pipeline/config/decoderconfigservice.py`

**Changes:**
- Add detection for `"AO-40"` and `"FUNCUBE"` in description/mode fields, returning `"ao40_fec"`.
- Insert before the existing `"G3RUH"` / `"APRS"` checks to avoid false matches.

### 6. TelemetryParser.parse (modified)

**File:** `backend/telemetry/parser.py`

**Changes:**
- Add `if protocol == "ao40_fec":` branch before the `unknown` fallback.
- This branch skips header parsing (no AX.25/CSP/CCSDS headers in AO-40 FEC frames).
- Looks up a satellite-specific parser using `_select_payload_parser_protocol("ao40_fec", sat_hint, None, parser_hint)`.
- If found, delegates to it; otherwise falls back to `_fallback_telemetry()`.

### 7. FUNcubeParser (new)

**File:** `backend/telemetry/parsers/funcube.py`

**Interface:**
```python
class FUNcubeParser:
    FRAME_SIZE = 256  # Expected AO-73 telemetry frame size in bytes

    def parse(self, payload: bytes) -> Dict[str, Any]:
        """Parse a 256-byte FUNcube telemetry frame.

        Returns:
            {
                "format": "funcube",
                "length": int,
                "values": {field_name: {"value": float, "unit": str}, ...},
                "raw_fields": {field_name_raw: int, ...}
            }
        Raises ValueError if payload is not 256 bytes.
        """
```

**Design:** Parses the frame as a sequential bitstream (MSB-first), extracting fields by bit width. Calibration uses four strategies derived from the FUNcube Data Warehouse source:

1. **Raw unsigned** — EPS counters, voltages, currents (no conversion)
2. **Linear scaling** — `raw * scale + bias` for solar panel temps, receiver temp, PA current
3. **Lookup table** — Pre-built arrays for sun sensors (`SOL_ILLUMINATION[1024]`), PA temperature (`PA_TEMPS_256[256]`), antenna temperature (`ANTS_TEMPS[256]`)
4. **Power-law** — PA forward/reverse power: `0.005 * raw^2.0629`
5. **Twos complement** — 8-bit signed for EPS boost converter and battery temperatures
6. **Boolean** — Single-bit flags for antenna deployment and SW status

Key telemetry subsystems:
- **EPS** — Solar panel voltages, battery voltage/current, boost converter temps, reboot count
- **ASIB** — Sun sensors (lookup), solar panel temps (linear), 3.3V/5V bus voltage/current
- **RF** — Receiver doppler, RSSI, temperature, TX/RX currents
- **PA** — Forward/reverse power (power-law), board temperature (lookup), board current (linear)
- **ANTS** — Antenna temperatures (lookup), deployment status (boolean)
- **SW** — DTMF command state, data validity flags, eclipse/safe mode flags

### 8. Parser Registration (modified)

**File:** `backend/telemetry/parser.py`

**Changes to `__init__()`:**
- Import and instantiate `FUNcubeParser`
- Register under protocol-aware keys:
  - `("ao40_fec", "FUNcube-1", None)`
  - `("ao40_fec", "AO-73", None)`

### 9. TelemetryParser._is_ao40_fec (new helper, optional)

Light auto-detection heuristic for AO-40 FEC frames when no protocol hint is provided. Since AO-40 FEC frames are 256 bytes with no standard header magic, this is low-confidence and only used as a last resort.

## Data Models

### FUNcube Telemetry Frame (256 bytes / realtime)

The frame is parsed as a bitstream (MSB-first). Fields are extracted sequentially by bit width. Calibration uses linear scaling, lookup tables, or power-law formulas depending on the subsystem. The layout below is derived from the FUNcube Data Warehouse source (`RealtimeEntity.readBinary()`).

```
Bits  Field                     Calibration                              Unit     Subsystem
----  ------------------------  ---------------------------------------  -------  ---------
 16   Solar Panel Voltage X     raw (unsigned)                           raw      EPS
 16   Solar Panel Voltage Y     raw (unsigned)                           raw      EPS
 16   Solar Panel Voltage Z     raw (unsigned)                           raw      EPS
 16   Total Photo Current       raw (unsigned)                           raw      EPS
 16   Battery Voltage           raw (unsigned)                           raw      EPS
 16   Total System Current      raw (unsigned)                           raw      EPS
 16   Reboot Count              raw (unsigned)                           raw      EPS
 16   EPS Software Errors       raw (unsigned)                           raw      EPS
  8   Boost Converter Temp 1    twos_complement(raw)                     °C       EPS
  8   Boost Converter Temp 2    twos_complement(raw)                     °C       EPS
  8   Boost Converter Temp 3    twos_complement(raw)                     °C       EPS
  8   Battery Temp              twos_complement(raw)                     °C       EPS
  8   Latch-Up Count 5V         raw (unsigned)                           count    EPS
  8   Latch-Up Count 3.3V       raw (unsigned)                           count    EPS
  8   Reset Cause               raw (unsigned)                           —        EPS
  8   PPT Mode                  raw (unsigned)                           —        EPS
 10   Sun Sensor X+             SOL_ILLUMINATION[raw] (lookup table)     V        ASIB
 10   Sun Sensor Y+             SOL_ILLUMINATION[raw] (lookup table)     V        ASIB
 10   Sun Sensor Z+             SOL_ILLUMINATION[raw] (lookup table)     V        ASIB
 10   Solar Panel Temp X+       raw * -0.2073 + 158.239                  °C       ASIB
 10   Solar Panel Temp X-       raw * -0.2083 + 159.227                  °C       ASIB
 10   Solar Panel Temp Y+       raw * -0.2076 + 158.656                  °C       ASIB
 10   Solar Panel Temp Y-       raw * -0.2087 + 159.045                  °C       ASIB
 10   3.3V Bus Voltage          raw * 4                                  mV       ASIB
 10   3.3V Bus Current          raw (unsigned)                           raw      ASIB
 10   5.0V Bus Voltage          raw * 6                                  mV       ASIB
  8   Receiver Doppler          raw (unsigned)                           raw      RF
  8   Receiver RSSI             raw (unsigned)                           raw      RF
  8   Receiver Temperature      raw * -0.857 + 193.672                   °C       RF
  8   Receive Current           raw (unsigned)                           raw      RF
  8   TX Current 3.3V Bus       raw (unsigned)                           raw      RF
  8   TX Current 5.0V Bus       raw (unsigned)                           raw      RF
  8   PA Reverse Power          0.005 * raw^2.0629                       mW       PA
  8   PA Forward Power          0.005 * raw^2.0629                       mW       PA
  8   PA Board Temperature      PA_TEMPS_256[raw] (lookup table)         °C       PA
  8   PA Board Current          raw * 0.5496 + 2.5425                    mA       PA
  8   Antenna Temp 0            ANTS_TEMPS[raw] (lookup table)           °C       ANTS
  8   Antenna Temp 1            ANTS_TEMPS[raw] (lookup table)           °C       ANTS
  1   Antenna Deployment 0      boolean                                  —        ANTS
  1   Antenna Deployment 1      boolean                                  —        ANTS
  1   Antenna Deployment 2      boolean                                  —        ANTS
  1   Antenna Deployment 3      boolean                                  —        ANTS
 24   (Sequence Number)         skipped (already known from frame header) —       —
  6   DTMF Command Count        raw (unsigned)                           count    SW
  5   DTMF Last Command         raw (unsigned)                           —        SW
  1   DTMF Command Success      boolean                                  —        SW
  1   Data Valid ASIB           boolean                                  —        SW
  1   Data Valid EPS            boolean                                  —        SW
  1   Data Valid PA             boolean                                  —        SW
  1   Data Valid RF             boolean                                  —        SW
  1   Data Valid iMTQ           boolean                                  —        SW
  1   Data Valid ANTS Bus-B     boolean                                  —        SW
  1   Data Valid ANTS Bus-A     boolean                                  —        SW
  1   In Eclipse Mode           boolean                                  —        SW
  1   In Safe Mode              boolean                                  —        SW
  1   Hardware ABF On/Off       boolean                                  —        SW
  1   Software ABF On/Off       boolean                                  —        SW
  1   Deployment Wait           boolean                                  —        SW
```

Total: 400 bits = 50 bytes of the realtime telemetry block (the 256-byte frame contains this block plus WOD history data).

**Calibration notes (from FCDW source):**
- `twos_complement(v)`: if v >= 128 then `~v ^ 255` (8-bit signed)
- `SOL_ILLUMINATION[]`: 1024-entry lookup table built from piecewise-linear interpolation of sun sensor ADC-to-voltage curve
- `PA_TEMPS_256[]`: 256-entry lookup table built from piecewise-linear interpolation of PA thermistor ADC-to-temperature curve
- `ANTS_TEMPS[]`: 256-entry lookup table built from ISIS antenna thermistor ADC-to-temperature curve (ADC = raw * 3300 / 255.75)
- PA power uses power-law: `0.005 * raw^2.0629`

*Source: `fcdw-funcube1-war/src/main/java/uk/me/g4dpz/fcdwfuncube1/domain/RealtimeEntity.java` and `TelemetryEntity.java`*

### DecoderConfig (existing, no schema changes)

The `DecoderConfig` dataclass already supports all needed fields:
- `framing: str` — will use `"ao40_fec"`
- `differential: bool` — will be `True` for DBPSK
- `baudrate: int` — will be `1200`
- `config_source: str` — will be `"satellite_config"`

### Protocol Hint Values (extended)

Current valid `protocol_hint` values: `"ax25"`, `"csp"`, `"ccsds"`, `"proprietary"`

New value: `"ao40_fec"` — raw payload frames from AO-40 FEC deframer, no standard link-layer header.

### TelemetryParser Result Shape (ao40_fec path)

```python
{
    "parser": "ao40_fec+FUNcubeParser",  # or "raw" if no sat parser found
    "protocol": "ao40_fec",
    "success": True,
    "telemetry": {
        "format": "funcube",
        "length": 256,
        "values": {
            "pa_temperature": {"value": 22.5, "unit": "°C"},
            "pa_current": {"value": 150.3, "unit": "mA"},
            # ... more fields
        },
        "raw_fields": {
            "pa_temperature_raw": 200,
            "pa_current_raw": 219,
            # ...
        }
    },
    "raw": {
        "packet_hex": "...",
        "payload_hex": "...",
        "payload_length": 256
    }
}
```

This shape is compatible with the existing `TelemetryValuesTab` frontend component, which iterates `telemetry.telemetry.values` and `telemetry.telemetry.raw_fields`.


## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

### Property 1: Non-AX.25 framing forwards raw bytes without HDLC wrapping

*For any* byte sequence and any framing value that is not `"ax25"` (including `"ao40_fec"` and `"doka"`), when `BPSKMessageHandler.handle_msg()` processes the PDU, the bytes forwarded to the callback should be identical to the input bytes — no `0x7E` flag bytes prepended or appended.

**Validates: Requirements 1.3**

### Property 2: Existing framing mappings are preserved

*For all* gr-satellites framing strings that had a defined mapping before this change (e.g., `"USP"` → `"usp"`, `"AX.25"` → `"ax25"`, `"GEOSCAN"` → `"geoscan"`, `"CCSDS Concatenated"` → `"ax25"`), calling `SatelliteConfigService._map_framing()` with those strings should return the same values as before.

**Validates: Requirements 2.3**

### Property 3: FUNcube parser produces complete structured output

*For any* random 256-byte payload, `FUNcubeParser.parse()` should return a dictionary containing a `"values"` key (dict of field names to objects each having `"value"` and `"unit"` keys) and a `"raw_fields"` key (dict of field names to integer values), with all defined layout fields present.

**Validates: Requirements 4.1, 4.3, 4.5**

### Property 4: FUNcube parser scaling round-trip

*For any* random 256-byte payload, parsing it with `FUNcubeParser` and then for each field recomputing `raw_fields[name] * scale + bias` should produce a value equal to `values[name]["value"]` within floating-point tolerance (1e-6).

**Validates: Requirements 4.2, 4.6**

### Property 5: Non-256-byte frames are rejected

*For any* byte sequence whose length is not 256, `FUNcubeParser.parse()` should return a result containing an `"error"` key indicating the unexpected frame length, and should not contain a `"values"` key.

**Validates: Requirements 4.4**

### Property 6: AO-40 FEC frames are routed to the FUNcube parser

*For any* 256-byte payload, when `TelemetryParser.parse()` is called with `protocol_hint="ao40_fec"` and `sat_hint` matching `"FUNcube-1"` or `"AO-73"`, the result `"parser"` field should contain `"FUNcubeParser"` and the result should contain parsed telemetry values.

**Validates: Requirements 5.2, 8.3**

### Property 7: AO-40 and FUNCUBE strings trigger ao40_fec framing detection

*For any* mode or description string that contains `"AO-40"` or `"FUNCUBE"` (case-insensitive), `DecoderConfigService._detect_framing()` should return `"ao40_fec"`.

**Validates: Requirements 6.1, 6.2**

### Property 8: Existing framing detection patterns are preserved

*For all* known detection inputs that previously mapped to specific framings (`"GEOSCAN"` → `"geoscan"`, `"USP"` → `"usp"`, `"DOKA"` → `"doka"`, `"G3RUH"` → `"ax25"`, `"AX.25"` → `"ax25"`), calling `DecoderConfigService._detect_framing()` should return the same framing values as before.

**Validates: Requirements 6.3**

### Property 9: AO-40 FEC protocol hint bypasses header parsing

*For any* byte sequence, when `TelemetryParser.parse()` is called with `protocol_hint="ao40_fec"`, the result should have `protocol` set to `"ao40_fec"` and should not contain `"frame"` (AX.25 header) or `"headers"` (CSP/CCSDS headers) keys in the result.

**Validates: Requirements 8.2**

## Error Handling

### BPSKFlowgraph

- If `ao40_fec_deframer` import fails (gr-satellites version too old), the `_process_buffer()` method should catch the `ImportError` and log an error. The existing `try/except` around the batch processing already handles this — the batch fails gracefully and the buffer is cleared.
- If the deframer produces no output (no valid frames in the batch), no callback is invoked — same behavior as existing deframers.

### BPSKMessageHandler

- If `handle_msg()` receives unexpected data types, the existing `try/except` logs the error and continues — no change needed.

### FUNcubeParser

- **Wrong frame size:** Returns `{"error": "Expected 256 bytes, got N", "length": N}` without raising an exception.
- **Struct unpack failure:** If a field extraction fails (e.g., payload truncated mid-field despite length check), the field is recorded with an `"error"` key in the values dict, and parsing continues for remaining fields. This follows the `GeoscanParser` pattern.
- **Overflow/underflow in scaling:** Python floats handle the range of values from 16-bit integers with linear scaling without overflow risk.

### TelemetryParser

- If the registered `FUNcubeParser` raises an exception, the `ao40_fec` branch catches it and falls back to `_fallback_telemetry()` (hex dump + payload analysis). This matches the existing pattern used by AX.25, CSP, and CCSDS paths.

### DecoderConfigService

- If `SatelliteConfigService.get_decoder_parameters()` fails for NORAD 39444, the service falls back to `_detect_from_metadata()` which will use the transmitter description/mode fields. If those also don't match, it falls back to smart defaults (ax25 framing). This is existing behavior.

## Testing Strategy

### Property-Based Testing

**Library:** [Hypothesis](https://hypothesis.readthedocs.io/) (Python)

Each correctness property from the design document will be implemented as a single Hypothesis test with a minimum of 100 examples per run. Tests will be tagged with comments referencing the design property.

**Tag format:** `# Feature: ao73-telemetry-decoder, Property N: <title>`

Property tests to implement:

1. **Property 1** — Generate random bytes (1–1000 length), create a mock PDU message, invoke `BPSKMessageHandler.handle_msg()` with `framing="ao40_fec"`, verify callback receives unmodified bytes.
2. **Property 2** — Parameterize over all pre-existing framing mapping entries, verify `_map_framing()` returns expected values.
3. **Property 3** — Generate random 256-byte payloads via `st.binary(min_size=256, max_size=256)`, parse with `FUNcubeParser`, verify output structure (values dict with value+unit, raw_fields dict).
4. **Property 4** — Generate random 256-byte payloads, parse, recompute engineering values from raw_fields using known scale/bias, compare within tolerance.
5. **Property 5** — Generate random bytes with `st.binary()` filtered to exclude length 256, verify parser returns error result.
6. **Property 6** — Generate random 256-byte payloads, call `TelemetryParser.parse(protocol_hint="ao40_fec", sat_hint=choice("FUNcube-1", "AO-73"))`, verify parser field contains "FUNcubeParser".
7. **Property 7** — Generate random strings, inject "AO-40" or "FUNCUBE" at random positions, call `_detect_framing()`, verify returns "ao40_fec".
8. **Property 8** — Parameterize over known detection inputs, verify `_detect_framing()` returns expected values.
9. **Property 9** — Generate random bytes, call `TelemetryParser.parse(protocol_hint="ao40_fec")`, verify no "frame" or "headers" keys in result.

### Unit Tests

Unit tests complement property tests for specific examples and edge cases:

- **Requirement 2.1, 2.2:** `_map_framing("AO-40 FEC") == "ao40_fec"` and `_map_framing("AO-40 FEC short") == "ao40_fec_short"`
- **Requirement 3.1–3.4:** `get_config("bpsk", satellite={"norad_id": 39444})` returns config with baudrate=1200, framing="ao40_fec", differential=True, config_source="satellite_config"
- **Requirement 5.1:** After `TelemetryParser.__init__()`, verify `("ao40_fec", "FUNcube-1", None)` and `("ao40_fec", "AO-73", None)` are in `payload_parsers`
- **Requirement 5.3:** Mock `FUNcubeParser.parse()` to raise an exception, verify `TelemetryParser.parse()` returns fallback telemetry
- **Requirement 8.1:** `BaseDecoder._get_payload_protocol()` returns `"ao40_fec"` when `self.framing == "ao40_fec"`
- **Edge case:** FUNcubeParser with all-zero 256-byte frame (valid but degenerate)
- **Edge case:** FUNcubeParser with all-0xFF 256-byte frame (maximum raw values)
- **Edge case:** Empty bytes passed to TelemetryParser with protocol_hint="ao40_fec"
