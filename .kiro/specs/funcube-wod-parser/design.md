# Design Document: FUNcube WOD Parser

## Overview

This design extends the existing `FUNcubeParser` in `backend/telemetry/parsers/funcube.py` to decode Whole Orbit Data (WOD) from AO-73 (FUNcube-1) telemetry frames. The change is entirely within the parser — no modifications to `TelemetryParser`, `BaseDecoder`, or any other pipeline component are needed.

### Frame Structure (from FCDW source)

A 256-byte AO-40 FEC decoded frame has this layout:

```
Byte 0:       Frame type (0–23)
Bytes 1–50:   Realtime telemetry block (400 bits = 50 bytes)
Bytes 51–255: Payload (205 bytes = 1640 bits)
```

The frame type determines what the payload contains:
- Frame types 0–11: WOD data
- Frame types 12, 16, 20: High-resolution data
- Frame types 13–15, 17–19, 21–23: Fitter messages

In the FCDW, the realtime processor skips the first byte (`hexString.substring(2, ...)`) before parsing the realtime block. The WOD processor concatenates the payload portions of all 12 WOD frames (types 0–11) and extracts 104 samples of 184 bits each. In our ground station, we receive one frame at a time, so we extract WOD samples from the single frame's payload region.

### Key Design Decisions

- **Modify `FUNcubeParser.parse()` in-place.** The parser already handles 256-byte frames. We add frame type extraction, adjust the realtime block read to skip byte 0, and add WOD extraction for frame types 0–11. This keeps the change minimal and backward-compatible.
- **WOD uses only LINEAR calibration.** All 14 WOD fields use `raw * scale + bias`. No lookup tables, power-law, or twos complement — just the existing `_calibrate` path with `CalType.LINEAR` fields. This is confirmed by the FCDW `WholeOrbitDataEntity` constructor which calls `scale()` for every field.
- **Reuse `_BitReader`.** The existing bitstream reader handles sequential MSB-first extraction. We create a new reader positioned at the WOD payload region to extract samples.
- **Single-frame WOD extraction.** The FCDW aggregates payloads from all 12 WOD frames before extracting 104 samples. We parse each frame independently, extracting as many complete 184-bit samples as fit in the payload of that single frame. With 1640 payload bits and 184 bits/sample, that's 8 complete samples per frame (8 × 184 = 1472 bits, with 168 bits remaining — not enough for a 9th sample).
- **No changes to TelemetryParser or pipeline.** The parser already routes `ao40_fec` frames to `FUNcubeParser`. The extended parse result (with `frame_type` and `wod_samples`) flows through unchanged. The frontend's `TelemetryValuesTab` renders `values` and `raw_fields` as before; `wod_samples` is additional data available for future UI enhancement.

## Architecture

```
                    256-byte AO-40 FEC frame
                              │
                    ┌─────────┴─────────┐
                    │  FUNcubeParser.parse()  │
                    └─────────┬─────────┘
                              │
                    ┌─────────┴─────────┐
                    │  Read byte 0 →     │
                    │  frame_type (0–23) │
                    └─────────┬─────────┘
                              │
                    ┌─────────┴─────────┐
                    │  _BitReader on     │
                    │  bytes 1–50        │
                    │  → realtime block  │
                    │  (existing logic)  │
                    └─────────┬─────────┘
                              │
                 ┌────────────┴────────────┐
                 │                         │
          frame_type 0–11           frame_type 12–23
                 │                         │
        ┌────────┴────────┐         Return result
        │  _BitReader on  │         (no wod_samples)
        │  bytes 51–255   │
        │  → extract 8    │
        │  WOD samples    │
        │  (184 bits each)│
        └────────┬────────┘
                 │
        Return result with
        frame_type + wod_samples
```

### Data Flow Summary

1. `FUNcubeParser.parse(payload)` receives a 256-byte frame
2. Extract `frame_type = payload[0]` (the first byte)
3. Create `_BitReader` starting at byte 1 (bit offset 8), parse the realtime block using `REALTIME_LAYOUT` (400 bits = 50 bytes, same as before)
4. If `frame_type` is in range 0–11:
   a. The reader is now at bit 408 (byte 51). The remaining payload is 205 bytes = 1640 bits.
   b. Extract complete 184-bit WOD samples using `WOD_LAYOUT` (floor(1640 / 184) = 8 samples)
   c. Each sample produces 14 calibrated fields
5. Return result dict with `frame_type`, existing `values`/`raw_fields`, and (for WOD frames) `wod_samples`

## Components and Interfaces

### 1. WOD Field Layout (new constant)

**File:** `backend/telemetry/parsers/funcube.py`

A new module-level constant `WOD_LAYOUT: List[Field]` defining the 14 WOD fields. All use `CalType.LINEAR` with the scale/bias values from `WholeOrbitDataEntity.java`:

```
Bits  Field                  Scale     Bias       Unit   Subsystem
----  ---------------------  --------  ---------  -----  ---------
 12   black_chassis_temp     -0.024    75.244     °C     WOD
 12   silver_chassis_temp    -0.024    74.750     °C     WOD
 12   black_panel_temp       -0.024    75.039     °C     WOD
 12   silver_panel_temp      -0.024    75.987     °C     WOD
 10   solar_panel_temp_x+    -0.2073   158.239    °C     WOD
 10   solar_panel_temp_x-    -0.2073   158.227    °C     WOD
 10   solar_panel_temp_y+    -0.2076   158.656    °C     WOD
 10   solar_panel_temp_y-    -0.2087   159.045    °C     WOD
 16   solar_panel_x_voltage   0.001    0.0        V      WOD
 16   solar_panel_y_voltage   0.001    0.0        V      WOD
 16   solar_panel_z_voltage   0.001    0.0        V      WOD
 16   total_photo_current     0.01     0.0        mA     WOD
 16   battery_voltage         0.001    0.0        V      WOD
 16   total_system_current    0.01     0.0        mA     WOD
                                                  Total: 184 bits
```

### 2. FUNcubeParser.parse() (modified)

**File:** `backend/telemetry/parsers/funcube.py`

**Changes:**

The `parse()` method is restructured to:

1. **Extract frame type** — `frame_type = payload[0]` before creating the `_BitReader`.
2. **Offset the bitstream reader** — Create `_BitReader(payload)` and skip the first 8 bits (frame type byte) before reading the realtime layout. This is equivalent to the FCDW's `hexString.substring(2, ...)`.
3. **Parse realtime block** — Same as current logic, iterating `REALTIME_LAYOUT`.
4. **Conditionally parse WOD** — If `0 <= frame_type <= 11`, use the reader (now positioned after the realtime block at bit 408) to extract WOD samples:
   - Calculate `remaining_bits = (256 * 8) - reader.pos`
   - `num_samples = remaining_bits // 184`
   - For each sample, read 14 fields from `WOD_LAYOUT`, calibrate, and append to `wod_samples` list
5. **Build result** — Always include `frame_type`. Include `wod_samples` only for WOD frames (types 0–11).

**Interface (unchanged):**
```python
def parse(self, payload: bytes) -> Dict[str, Any]:
```

**Return shape for WOD frames:**
```python
{
    "format": "funcube",
    "length": 256,
    "frame_type": 3,          # NEW
    "values": { ... },         # realtime block (unchanged)
    "raw_fields": { ... },     # realtime raw values (unchanged)
    "wod_samples": [           # NEW — only present for frame types 0–11
        {
            "black_chassis_temp": {"value": 23.45, "raw": 2158, "unit": "°C"},
            "silver_chassis_temp": {"value": 22.10, "raw": 2194, "unit": "°C"},
            ...  # 14 fields per sample
        },
        ...  # up to 8 samples per frame
    ]
}
```

**Return shape for non-WOD frames:**
```python
{
    "format": "funcube",
    "length": 256,
    "frame_type": 15,          # NEW
    "values": { ... },         # realtime block (unchanged)
    "raw_fields": { ... },     # realtime raw values (unchanged)
    # no "wod_samples" key
}
```

### 3. _BitReader (unchanged)

The existing `_BitReader` class is reused without modification. The `read_uint(n)` method handles arbitrary bit widths, and the `pos` property lets us calculate remaining bits for WOD sample counting.

### 4. WOD Sample Parsing Helper (new private method)

**File:** `backend/telemetry/parsers/funcube.py`

A new private method `_parse_wod_samples(reader: _BitReader) -> List[Dict]` that:
1. Calculates how many complete 184-bit samples fit in the remaining bits
2. For each sample, iterates `WOD_LAYOUT`, reads raw values, applies `_calibrate()`, and builds the sample dict
3. Returns the list of sample dicts

This keeps the main `parse()` method clean and makes WOD parsing independently testable.

### 5. Backward Compatibility

The existing `parse()` method currently creates a `_BitReader` starting at byte 0 of the payload and reads the realtime layout from bit 0. The FCDW source shows that byte 0 is the frame type, and the realtime block starts at byte 1. This means the current parser is reading the frame type byte as part of the first realtime field (`solar_panel_voltage_x`), which shifts all subsequent fields by 8 bits.

However, since the current parser has been working and tests pass with this behavior, we need to handle this carefully. The frame type byte is being consumed as the high byte of the first 16-bit field. To maintain backward compatibility while adding correct WOD support:

- Read `frame_type = payload[0]` separately
- Skip the first 8 bits in the `_BitReader` before parsing the realtime layout
- This corrects the realtime parsing to match the FCDW reference implementation
- The `frame_type` field is added to the result

Note: This is technically a correction to the realtime parsing, not just a WOD addition. The existing tests use synthetic payloads (all-zeros, all-0xFF) where the frame type byte doesn't affect the test assertions, so this correction is safe.

## Data Models

### WOD Sample (new)

Each WOD sample is a dictionary with 14 fields:

```python
{
    "field_name": {
        "value": float,   # calibrated engineering value (raw * scale + bias)
        "raw": int,        # unsigned integer from bitstream
        "unit": str        # engineering unit label
    },
    ...
}
```

### WOD Field Layout (184 bits per sample)

All fields use linear calibration: `value = raw * scale + bias`

| # | Field | Bits | Scale | Bias | Unit |
|---|-------|------|-------|------|------|
| 1 | black_chassis_temp | 12 | -0.024 | 75.244 | °C |
| 2 | silver_chassis_temp | 12 | -0.024 | 74.750 | °C |
| 3 | black_panel_temp | 12 | -0.024 | 75.039 | °C |
| 4 | silver_panel_temp | 12 | -0.024 | 75.987 | °C |
| 5 | solar_panel_temp_x_plus | 10 | -0.2073 | 158.239 | °C |
| 6 | solar_panel_temp_x_minus | 10 | -0.2073 | 158.227 | °C |
| 7 | solar_panel_temp_y_plus | 10 | -0.2076 | 158.656 | °C |
| 8 | solar_panel_temp_y_minus | 10 | -0.2087 | 159.045 | °C |
| 9 | solar_panel_x_voltage | 16 | 0.001 | 0.0 | V |
| 10 | solar_panel_y_voltage | 16 | 0.001 | 0.0 | V |
| 11 | solar_panel_z_voltage | 16 | 0.001 | 0.0 | V |
| 12 | total_photo_current | 16 | 0.01 | 0.0 | mA |
| 13 | battery_voltage | 16 | 0.001 | 0.0 | V |
| 14 | total_system_current | 16 | 0.01 | 0.0 | mA |

Total: 4×12 + 4×10 + 6×16 = 48 + 40 + 96 = 184 bits per sample

*Source: `WholeOrbitDataEntity.java` constructor — each field uses `scale(getBitsAsULong(bits, binaryString), scale, bias)`*

### Frame Type Allocation (from FCDW Receiver.java)

| Frame Type | Content | Processing |
|-----------|---------|------------|
| 0–11 | WOD (Whole Orbit Data) | 12 frames × payload → 104 samples total (8–9 per frame) |
| 12, 16, 20 | High-resolution data | Separate processor |
| 13–15, 17–19, 21–23 | Fitter messages | Separate processor |

### Parse Result Structure (extended)

The existing result shape is preserved. Two new keys are added:

- `"frame_type"` (int): Always present for valid 256-byte frames
- `"wod_samples"` (list): Only present when `frame_type` is 0–11

This is additive — no existing keys are removed or renamed.

## Correctness Properties

### Property 1: WOD field count and bit total

*For any* valid WOD sample extraction, the WOD layout SHALL contain exactly 14 fields totaling exactly 184 bits (4×12 + 4×10 + 6×16).

**Validates: Requirements 1.1, 1.2**

### Property 2: Frame type extraction

*For any* 256-byte payload, `frame_type` in the parse result SHALL equal `payload[0]`.

**Validates: Requirements 2.1, 2.4**

### Property 3: WOD frame classification

*For any* 256-byte payload where `payload[0]` is in range 0–11, the parse result SHALL contain a `"wod_samples"` key with a non-empty list. *For any* 256-byte payload where `payload[0]` is outside 0–11, the parse result SHALL NOT contain a `"wod_samples"` key.

**Validates: Requirements 2.2, 2.3**

### Property 4: WOD sample count per frame

*For any* 256-byte WOD frame, the number of WOD samples SHALL be `floor((256*8 - 408) / 184) = floor(1640 / 184) = 8`.

**Validates: Requirements 3.2, 3.5**

### Property 5: WOD calibration round-trip

*For any* WOD sample field, recomputing `raw * scale + bias` from the `"raw"` value SHALL produce a result equal to the `"value"` within floating-point tolerance of 1e-6.

**Validates: Requirements 4.1, 4.4**

### Property 6: WOD sample structure

*For any* WOD sample in the result, each of the 14 fields SHALL contain `"value"` (float), `"raw"` (int), and `"unit"` (str) keys.

**Validates: Requirements 4.2, 4.3, 6.2**

### Property 7: Backward-compatible realtime output

*For any* 256-byte payload, the parse result SHALL contain `"values"` and `"raw_fields"` keys with the same field names as the current parser output. The `"format"` SHALL be `"funcube"`.

**Validates: Requirements 5.1, 5.4, 6.3**

### Property 8: Non-WOD frames preserve existing structure

*For any* 256-byte payload where `payload[0]` is outside 0–11, the parse result SHALL have the same keys as the current parser output plus `"frame_type"`, and SHALL NOT contain `"wod_samples"`.

**Validates: Requirements 5.2**

### Property 9: Error frames unchanged

*For any* payload that is not 256 bytes, the parse result SHALL contain an `"error"` key and SHALL NOT contain `"values"`, `"frame_type"`, or `"wod_samples"`.

**Validates: Requirements 5.3**

## Error Handling

### Frame Size Validation

Unchanged — non-256-byte frames return `{"error": "Expected 256 bytes, got N", "length": N}` without `frame_type` or `wod_samples`.

### WOD Sample Extraction Errors

If a `_BitReader` read fails during WOD sample extraction (e.g., insufficient bits for a complete sample), the partially-extracted samples are returned and the error is silently skipped. The `num_samples` calculation using `floor(remaining_bits / 184)` prevents this in practice, but the guard handles corrupted frames gracefully.

### Frame Type Out of Range

Frame type values 0–255 are all valid byte values. Only 0–11 trigger WOD extraction. Values 12–23 are other payload types (fitter, high-res). Values 24–255 are undefined but handled gracefully — the realtime block is parsed normally, no WOD extraction, no error.

## Testing Strategy

### Unit Tests

1. **WOD layout validation** — Verify `WOD_LAYOUT` has 14 fields totaling 184 bits
2. **Frame type extraction** — Construct frames with known byte 0, verify `frame_type` in result
3. **WOD frame detection** — Frame types 0–11 produce `wod_samples`; 12–23 do not
4. **WOD sample count** — WOD frames produce exactly 8 samples
5. **WOD calibration** — Construct frame with known raw values, verify calibrated output matches `raw * scale + bias`
6. **WOD sample structure** — Each sample has 14 fields, each with `value`, `raw`, `unit`
7. **Backward compatibility** — Realtime `values` and `raw_fields` still present for all frame types
8. **Non-256-byte frames** — Error result unchanged, no `frame_type` or `wod_samples`
9. **All-zeros WOD frame** — Frame type 0, all fields produce `bias` values
10. **All-0xFF WOD frame** — Maximum raw values, verify calibration doesn't overflow
11. **Round-trip property** — For each WOD field, `raw * scale + bias ≈ value` within 1e-6

### Integration Tests

12. **TelemetryParser pipeline** — WOD frame through `TelemetryParser.parse(protocol_hint="ao40_fec")` returns result with `wod_samples`
13. **Non-WOD through pipeline** — Frame type 15 through pipeline returns result without `wod_samples`

