# Implementation Plan: AO-73 Telemetry Decoder

## Overview

Add end-to-end AO-73 (FUNcube-1) telemetry decoding: AO-40 FEC deframing in the BPSK decoder, framing mapping fixes in the configuration layer, a new FUNcube telemetry parser for 256-byte housekeeping frames, and protocol routing through TelemetryParser. All changes are Python backend; the frontend already renders the `{values, raw_fields}` shape.

## Tasks

- [x] 1. Fix framing mappings in SatelliteConfigService and DecoderConfigService
  - [x] 1.1 Update `SatelliteConfigService._map_framing()` to map `"AO-40 FEC"` → `"ao40_fec"` and `"AO-40 FEC short"` → `"ao40_fec_short"`
    - Edit the `mapping` dict in `backend/satconfig/config.py`
    - Verify all existing mappings are preserved (no other changes to the dict)
    - _Requirements: 2.1, 2.2, 2.3_

  - [ ]* 1.2 Write property test for existing framing mappings preservation (Property 2)
    - **Property 2: Existing framing mappings are preserved**
    - Parameterize over all pre-existing mapping entries, verify `_map_framing()` returns expected values
    - **Validates: Requirements 2.3**

  - [x] 1.3 Add AO-40 FEC and FUNCUBE detection in `DecoderConfigService._detect_framing()`
    - Edit `backend/pipeline/config/decoderconfigservice.py`
    - Add `"AO-40"` and `"FUNCUBE"` checks in description/mode fields, returning `"ao40_fec"`
    - Insert before the existing `"G3RUH"` / `"APRS"` checks to avoid false matches
    - _Requirements: 6.1, 6.2, 6.3_

  - [ ]* 1.4 Write property test for AO-40/FUNCUBE framing detection (Property 7)
    - **Property 7: AO-40 and FUNCUBE strings trigger ao40_fec framing detection**
    - Generate random strings, inject "AO-40" or "FUNCUBE" at random positions, verify returns "ao40_fec"
    - **Validates: Requirements 6.1, 6.2**

  - [ ]* 1.5 Write property test for existing framing detection preservation (Property 8)
    - **Property 8: Existing framing detection patterns are preserved**
    - Parameterize over known detection inputs (GEOSCAN, USP, DOKA, G3RUH, AX.25), verify unchanged results
    - **Validates: Requirements 6.3**

- [x] 2. Add AO-40 FEC deframer support in BPSK decoder
  - [x] 2.1 Add `ao40_fec` deframer branch in `BPSKFlowgraph._process_buffer()`
    - Edit `backend/demodulators/bpskdecoder.py`
    - Add import for `ao40_fec_deframer` from `satellites.components.deframers.ao40_fec_deframer`
    - Add `elif self.framing == "ao40_fec":` branch that instantiates the deframer and sets `frame_info = "AO40_FEC"`
    - Connect: `source → demod → deframer`, `deframer "out" → msg_handler "in"`
    - _Requirements: 1.1, 1.2, 1.4_

  - [x] 2.2 Add `ao40_fec` payload protocol in `BaseDecoder._get_payload_protocol()`
    - Edit `backend/demodulators/basedecoder.py`
    - Add `elif self.framing == "ao40_fec": return "ao40_fec"` to the framing-to-protocol mapping
    - _Requirements: 8.1_

  - [ ]* 2.3 Write property test for non-AX.25 framing raw byte forwarding (Property 1)
    - **Property 1: Non-AX.25 framing forwards raw bytes without HDLC wrapping**
    - Generate random bytes, create mock PDU, invoke `BPSKMessageHandler.handle_msg()` with `framing="ao40_fec"`, verify callback receives unmodified bytes
    - **Validates: Requirements 1.3**

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Implement FUNcube telemetry parser
  - [x] 4.1 Create `backend/telemetry/parsers/funcube.py` with `FUNcubeParser` class
    - Implement the sequential bitstream parser (MSB-first) for 256-byte frames
    - Define the field layout table with bit widths, calibration strategies, and units per the design data model
    - Implement calibration strategies: raw unsigned, linear scaling (`raw * scale + bias`), lookup tables (`SOL_ILLUMINATION`, `PA_TEMPS_256`, `ANTS_TEMPS`), power-law (`0.005 * raw^2.0629`), twos complement (8-bit signed), and boolean flags
    - Build lookup tables from the FCDW Java source piecewise-linear interpolation data
    - Return `{"format": "funcube", "length": int, "values": {...}, "raw_fields": {...}}`
    - Return error result for non-256-byte frames
    - Reference: `fcdw-funcube1-war/src/main/java/uk/me/g4dpz/fcdwfuncube1/domain/RealtimeEntity.java`
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5_

  - [ ]* 4.2 Write property test for complete structured output (Property 3)
    - **Property 3: FUNcube parser produces complete structured output**
    - Generate random 256-byte payloads, parse with FUNcubeParser, verify output has `values` dict (each with `value` + `unit`) and `raw_fields` dict with all layout fields present
    - **Validates: Requirements 4.1, 4.3, 4.5**

  - [ ]* 4.3 Write property test for scaling round-trip (Property 4)
    - **Property 4: FUNcube parser scaling round-trip**
    - Generate random 256-byte payloads, parse, recompute engineering values from raw_fields using known scale/bias, compare within tolerance (1e-6)
    - **Validates: Requirements 4.2, 4.6**

  - [ ]* 4.4 Write property test for non-256-byte frame rejection (Property 5)
    - **Property 5: Non-256-byte frames are rejected**
    - Generate random bytes excluding length 256, verify parser returns error result without `values` key
    - **Validates: Requirements 4.4**

- [x] 5. Register FUNcube parser and add ao40_fec protocol path in TelemetryParser
  - [x] 5.1 Add `ao40_fec` protocol branch in `TelemetryParser.parse()`
    - Edit `backend/telemetry/parser.py`
    - Add `"ao40_fec"` to the valid `protocol_hint` values check
    - Add `if protocol == "ao40_fec":` branch before the `unknown` fallback
    - Skip header parsing (no AX.25/CSP/CCSDS headers), look up satellite-specific parser via `_select_payload_parser_protocol("ao40_fec", sat_hint, None, parser_hint)`
    - If parser found, delegate to it; otherwise fall back to `_fallback_telemetry()`
    - Catch exceptions from satellite parser and fall back gracefully
    - _Requirements: 8.2, 8.3, 5.2, 5.3_

  - [x] 5.2 Register FUNcubeParser in `TelemetryParser.__init__()`
    - Import `FUNcubeParser` from `telemetry.parsers.funcube`
    - Register under keys: `("ao40_fec", "FUNcube-1", None)` and `("ao40_fec", "AO-73", None)`
    - _Requirements: 5.1_

  - [ ]* 5.3 Write property test for ao40_fec routing to FUNcubeParser (Property 6)
    - **Property 6: AO-40 FEC frames are routed to the FUNcube parser**
    - Generate random 256-byte payloads, call `TelemetryParser.parse(protocol_hint="ao40_fec", sat_hint=choice("FUNcube-1", "AO-73"))`, verify parser field contains "FUNcubeParser"
    - **Validates: Requirements 5.2, 8.3**

  - [ ]* 5.4 Write property test for ao40_fec bypassing header parsing (Property 9)
    - **Property 9: AO-40 FEC protocol hint bypasses header parsing**
    - Generate random bytes, call `TelemetryParser.parse(protocol_hint="ao40_fec")`, verify no `frame` or `headers` keys in result
    - **Validates: Requirements 8.2**

- [x] 6. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. Wire end-to-end: verify AO-73 auto-configuration
  - [x] 7.1 Write unit tests for AO-73 decoder config resolution
    - Test `DecoderConfigService.get_config("bpsk", satellite={"norad_id": 39444})` returns config with baudrate=1200, framing="ao40_fec", differential=True, config_source="satellite_config"
    - Test `BaseDecoder._get_payload_protocol()` returns `"ao40_fec"` when `self.framing == "ao40_fec"`
    - Test `TelemetryParser.__init__()` has `("ao40_fec", "FUNcube-1", None)` and `("ao40_fec", "AO-73", None)` in `payload_parsers`
    - Test FUNcubeParser with all-zero and all-0xFF 256-byte frames (edge cases)
    - Test TelemetryParser with empty bytes and protocol_hint="ao40_fec" (edge case)
    - Test FUNcubeParser exception fallback in TelemetryParser
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 5.1, 5.3, 8.1_

- [x] 8. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Property tests validate universal correctness properties from the design document
- The frontend already renders `{values, raw_fields}` via `TelemetryValuesTab` — no frontend changes needed (Requirement 7 is satisfied by the existing component)
- The FCDW Java source (`RealtimeEntity.java`, `TelemetryEntity.java`) is the authoritative reference for lookup tables and calibration constants
