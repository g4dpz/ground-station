# Implementation Plan: FUNcube WOD Parser

## Overview

Extend the existing `FUNcubeParser` in `backend/telemetry/parsers/funcube.py` to decode Whole Orbit Data (WOD) from AO-73 frame types 0–11. This involves adding the WOD field layout constant, modifying `parse()` to extract the frame type byte and skip it before realtime parsing, adding a `_parse_wod_samples()` helper, and updating existing tests to account for the byte-0 skip correction.

## Tasks

- [x] 1. Define WOD_LAYOUT constant and modify parse() for frame type extraction
  - [x] 1.1 Add `WOD_LAYOUT` constant to `backend/telemetry/parsers/funcube.py`
    - Define a module-level `WOD_LAYOUT: List[Field]` with 14 fields, all using `CalType.LINEAR`
    - Field order and calibration per design: black_chassis_temp (12-bit, -0.024, 75.244, °C), silver_chassis_temp (12-bit, -0.024, 74.750, °C), black_panel_temp (12-bit, -0.024, 75.039, °C), silver_panel_temp (12-bit, -0.024, 75.987, °C), solar_panel_temp_x_plus (10-bit, -0.2073, 158.239, °C), solar_panel_temp_x_minus (10-bit, -0.2073, 158.227, °C), solar_panel_temp_y_plus (10-bit, -0.2076, 158.656, °C), solar_panel_temp_y_minus (10-bit, -0.2087, 159.045, °C), solar_panel_x_voltage (16-bit, 0.001, 0.0, V), solar_panel_y_voltage (16-bit, 0.001, 0.0, V), solar_panel_z_voltage (16-bit, 0.001, 0.0, V), total_photo_current (16-bit, 0.01, 0.0, mA), battery_voltage (16-bit, 0.001, 0.0, V), total_system_current (16-bit, 0.01, 0.0, mA)
    - Total: 4×12 + 4×10 + 6×16 = 184 bits per sample
    - All fields use subsystem="WOD"
    - _Requirements: 1.1, 1.2_

  - [x] 1.2 Modify `FUNcubeParser.parse()` to extract frame type and skip byte 0
    - Extract `frame_type = payload[0]` before creating `_BitReader`
    - After creating `_BitReader(payload)`, call `reader.read_uint(8)` to skip the frame type byte before iterating `REALTIME_LAYOUT`
    - Add `"frame_type": frame_type` to the result dict
    - This corrects the realtime parsing to match the FCDW reference (byte 0 is frame type, not part of realtime block)
    - _Requirements: 2.1, 2.4, 5.1_

  - [ ]* 1.3 Write property test for WOD field count and bit total (Property 1)
    - **Property 1: WOD field count and bit total**
    - Verify `WOD_LAYOUT` has exactly 14 fields totaling exactly 184 bits
    - **Validates: Requirements 1.1, 1.2**

  - [ ]* 1.4 Write property test for frame type extraction (Property 2)
    - **Property 2: Frame type extraction**
    - Generate random 256-byte payloads, verify `result["frame_type"] == payload[0]`
    - **Validates: Requirements 2.1, 2.4**

- [x] 2. Implement WOD sample parsing
  - [x] 2.1 Add `_parse_wod_samples()` helper method to `FUNcubeParser`
    - New private method: `_parse_wod_samples(self, reader: _BitReader) -> List[Dict]`
    - Calculate `remaining_bits = (256 * 8) - reader.pos`
    - Calculate `num_samples = remaining_bits // 184`
    - For each sample, iterate `WOD_LAYOUT`, read raw values via `reader.read_uint(field.bits)`, apply `_calibrate()`, build sample dict with `{"value": calibrated, "raw": raw_int, "unit": field.unit}` per field
    - Return list of sample dicts
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 4.1, 4.2, 4.3_

  - [x] 2.2 Wire WOD parsing into `parse()` method
    - After realtime block parsing, check `if 0 <= frame_type <= 11:`
    - Call `self._parse_wod_samples(reader)` and add result as `"wod_samples"` key
    - For frame types outside 0–11, do not add `"wod_samples"` key
    - _Requirements: 2.2, 2.3, 6.1, 6.2_

  - [ ]* 2.3 Write property test for WOD frame classification (Property 3)
    - **Property 3: WOD frame classification**
    - Generate 256-byte payloads with byte 0 in 0–11: verify `"wod_samples"` present and non-empty
    - Generate 256-byte payloads with byte 0 in 12–255: verify `"wod_samples"` absent
    - **Validates: Requirements 2.2, 2.3**

  - [ ]* 2.4 Write property test for WOD sample count per frame (Property 4)
    - **Property 4: WOD sample count per frame**
    - Generate 256-byte WOD frames, verify exactly 8 samples returned (floor(1640/184) = 8)
    - **Validates: Requirements 3.2, 3.5**

  - [ ]* 2.5 Write property test for WOD calibration round-trip (Property 5)
    - **Property 5: WOD calibration round-trip**
    - For each WOD sample field, verify `raw * scale + bias ≈ value` within 1e-6
    - **Validates: Requirements 4.1, 4.4**

  - [ ]* 2.6 Write property test for WOD sample structure (Property 6)
    - **Property 6: WOD sample structure**
    - For each WOD sample, verify all 14 fields present, each with `"value"` (float/int), `"raw"` (int), `"unit"` (str)
    - **Validates: Requirements 4.2, 4.3, 6.2**

- [x] 3. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Update existing tests for byte-0 skip correction
  - [x] 4.1 Update `backend/tests/test_funcube_parser.py` for frame type and byte-0 skip
    - Update `TestFUNcubeParserStructure` tests to verify `"frame_type"` is present in result
    - Update `test_all_zeros_frame` and `test_all_ff_frame` to account for the byte-0 skip (frame type byte no longer consumed as part of first realtime field)
    - Verify existing field count (57 fields) is unchanged
    - Verify `"format"` is still `"funcube"`
    - _Requirements: 5.1, 5.4, 6.3_

  - [x] 4.2 Update `backend/tests/test_ao73_e2e.py` for frame type in pipeline output
    - Update `TestEndToEndParsing` tests to verify `"frame_type"` is present in `result["telemetry"]`
    - Verify WOD frames (byte 0 in 0–11) produce `"wod_samples"` through the pipeline
    - Verify non-WOD frames do not produce `"wod_samples"`
    - _Requirements: 7.1, 7.2_

  - [x] 4.3 Update `backend/tests/test_telemetry_ao40fec.py` for frame type in pipeline output
    - Update tests to verify `"frame_type"` is present in telemetry result for 256-byte frames
    - _Requirements: 7.1, 7.2_

  - [ ]* 4.4 Write property test for backward-compatible realtime output (Property 7)
    - **Property 7: Backward-compatible realtime output**
    - Generate random 256-byte payloads, verify `"values"` and `"raw_fields"` present, `"format"` is `"funcube"`
    - **Validates: Requirements 5.1, 5.4, 6.3**

  - [ ]* 4.5 Write property test for non-WOD frames preserve existing structure (Property 8)
    - **Property 8: Non-WOD frames preserve existing structure**
    - Generate 256-byte payloads with byte 0 outside 0–11, verify same keys as current output plus `"frame_type"`, no `"wod_samples"`
    - **Validates: Requirements 5.2**

  - [ ]* 4.6 Write property test for error frames unchanged (Property 9)
    - **Property 9: Error frames unchanged**
    - Generate payloads of length != 256, verify `"error"` present, no `"values"`, `"frame_type"`, or `"wod_samples"`
    - **Validates: Requirements 5.3**

- [x] 5. Write WOD-specific unit tests
  - [x] 5.1 Add WOD unit tests to `backend/tests/test_funcube_parser.py`
    - Test WOD layout has 14 fields totaling 184 bits
    - Test all-zeros WOD frame (type 0): 8 samples, all fields equal bias values
    - Test all-0xFF WOD frame: maximum raw values, verify calibration doesn't overflow
    - Test known raw values produce expected calibrated output for each WOD field
    - Test frame type 11 (last WOD type) produces wod_samples
    - Test frame type 12 (first non-WOD type) does not produce wod_samples
    - _Requirements: 1.1, 1.2, 2.2, 2.3, 3.2, 4.1, 4.2, 4.3_

- [x] 6. Write integration/pipeline tests for WOD
  - [x] 6.1 Add WOD pipeline tests to `backend/tests/test_telemetry_ao40fec.py` or `backend/tests/test_ao73_e2e.py`
    - Test WOD frame (byte 0 = 3) through `TelemetryParser.parse(protocol_hint="ao40_fec", sat_hint="FUNcube-1")` returns result with `"wod_samples"` containing 8 samples
    - Test non-WOD frame (byte 0 = 15) through pipeline returns result without `"wod_samples"`
    - Verify `"frame_type"` is present in pipeline telemetry output
    - _Requirements: 7.1, 7.2, 7.3_

- [x] 7. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for faster MVP
- Each task references specific requirements for traceability
- Property tests validate the 9 correctness properties from the design document
- The byte-0 skip correction (task 1.2) is technically a fix to realtime parsing — existing tests use synthetic payloads where this is safe
- No changes needed to `TelemetryParser`, `BaseDecoder`, or any pipeline component — the extended result flows through unchanged
- Tests run from `backend/` using: `ALEMBIC_CONTEXT=1 .venv/bin/pytest tests/<file> -v --override-ini="addopts="`
- Heavy deps (numpy, gnuradio, satellites) must be stubbed via `sys.modules` mocking in test files
