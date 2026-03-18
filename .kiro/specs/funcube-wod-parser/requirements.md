# Requirements Document

## Introduction

This feature adds Whole Orbit Data (WOD) parsing to the existing FUNcube-1 (AO-73) telemetry decoder. The AO-40 FEC 256-byte frame contains a 50-byte realtime telemetry block (already parsed by `FUNcubeParser`) followed by payload data whose content depends on the frame type. Frame types 0–11 carry WOD data: 12 frames × 206 payload bytes = 2472 bytes = 104 WOD samples × 184 bits each, covering one complete orbit at 1-minute intervals. Each WOD sample contains 14 fields (4 chassis/panel temperatures at 12-bit, 4 solar panel temperatures at 10-bit, and 6 EPS values at 16-bit) with linear calibration. The existing `FUNcubeParser` currently parses only the realtime block and ignores the remaining frame payload. This feature extends the parser to detect WOD frames, decode the WOD samples, and present them alongside the realtime telemetry through the existing frontend display pipeline.

The WOD field layout and calibration are derived from the authoritative FUNcube Data Warehouse (FCDW) Java source code (`WholeOrbitDataEntity.java`), written by the user.

## Glossary

- **FUNcube_Parser**: The `FUNcubeParser` class in `backend/telemetry/parsers/funcube.py` that decodes AO-73 telemetry frames
- **Telemetry_Parser**: The `TelemetryParser` class in `backend/telemetry/parser.py` that routes decoded frames to satellite-specific parsers
- **WOD_Sample**: A single Whole Orbit Data measurement containing 14 telemetry fields sampled at one point during an orbit, encoded as 184 bits in the frame payload
- **Frame_Type**: An integer (0–23) identifying the content type of the payload portion of a 256-byte AO-40 FEC frame; frame types 0–11 carry WOD data
- **Realtime_Block**: The first 50 bytes (400 bits) of every 256-byte frame, containing current satellite housekeeping telemetry (already parsed)
- **WOD_Payload**: The bytes following the realtime block in a 256-byte frame, containing WOD samples when the frame type is 0–11
- **Bitstream_Reader**: The `_BitReader` class in `funcube.py` that reads fields sequentially from an MSB-first bitstream
- **Frontend_Telemetry_Viewer**: The React component (`TelemetryValuesTab`) that displays decoded telemetry values and raw fields

## Requirements

### Requirement 1: WOD Frame Layout Definition

**User Story:** As a ground station operator, I want the FUNcube parser to know the WOD field layout, so that WOD samples can be decoded into engineering values.

#### Acceptance Criteria

1. THE FUNcube_Parser SHALL define a WOD field layout containing 14 fields per sample in the following order: black chassis temperature (12-bit, linear: raw × −0.024 + 75.244, °C), silver chassis temperature (12-bit, linear: raw × −0.024 + 74.750, °C), black panel temperature (12-bit, linear: raw × −0.024 + 75.039, °C), silver panel temperature (12-bit, linear: raw × −0.024 + 75.987, °C), solar panel temp X+ (10-bit, linear: raw × −0.2073 + 158.239, °C), solar panel temp X− (10-bit, linear: raw × −0.2073 + 158.227, °C), solar panel temp Y+ (10-bit, linear: raw × −0.2076 + 158.656, °C), solar panel temp Y− (10-bit, linear: raw × −0.2087 + 159.045, °C), solar panel X voltage (16-bit, linear: raw × 0.001, V), solar panel Y voltage (16-bit, linear: raw × 0.001, V), solar panel Z voltage (16-bit, linear: raw × 0.001, V), total photo current (16-bit, linear: raw × 0.01, mA), battery voltage (16-bit, linear: raw × 0.001, V), total system current (16-bit, linear: raw × 0.01, mA)
2. THE FUNcube_Parser SHALL define each WOD field with a total of 184 bits per WOD_Sample (4 × 12 + 4 × 10 + 6 × 16 = 184 bits)

### Requirement 2: WOD Frame Type Identification

**User Story:** As a ground station operator, I want the parser to identify the frame type from the decoded AO-40 FEC frame, so that WOD data is decoded only when present.

#### Acceptance Criteria

1. WHEN the FUNcube_Parser receives a 256-byte frame, THE FUNcube_Parser SHALL determine the frame type from the frame content (the first byte of the 256-byte AO-40 FEC decoded block is the frame type identifier, per the FCDW reference implementation)
2. WHEN the frame type value is in the range 0–11, THE FUNcube_Parser SHALL classify the frame as a WOD frame and decode WOD samples from the payload region following the realtime block
3. WHEN the frame type value is outside the range 0–11, THE FUNcube_Parser SHALL classify the frame as a non-WOD frame and parse only the realtime block
4. THE FUNcube_Parser SHALL include the frame type value in the parse result under the key "frame_type"

### Requirement 3: WOD Sample Extraction from Frame Payload

**User Story:** As a ground station operator, I want WOD samples to be extracted from the frame payload after the realtime block, so that I can see historical orbit data.

#### Acceptance Criteria

1. WHEN the FUNcube_Parser parses a WOD frame, THE FUNcube_Parser SHALL read past the frame type byte and the realtime block to reach the WOD payload region
2. WHEN the FUNcube_Parser reaches the WOD payload region, THE FUNcube_Parser SHALL extract as many complete 184-bit WOD samples as fit in the remaining bits
3. WHEN the FUNcube_Parser extracts WOD samples, THE FUNcube_Parser SHALL decode each sample using the WOD field layout and calibration defined in Requirement 1
4. THE FUNcube_Parser SHALL include the decoded WOD samples in the parse result under the key "wod_samples" as a list of dictionaries, each containing field names mapped to calibrated values with units
5. IF the remaining bits after the realtime block are insufficient for a complete WOD sample, THEN THE FUNcube_Parser SHALL not attempt to decode a partial sample

### Requirement 4: WOD Sample Calibration

**User Story:** As a ground station operator, I want WOD field values to be converted to engineering units, so that I can interpret the satellite's historical thermal and power state.

#### Acceptance Criteria

1. WHEN the FUNcube_Parser decodes a WOD sample, THE FUNcube_Parser SHALL apply linear calibration (raw × scale + bias) to each field using the scale and bias values defined in Requirement 1
2. WHEN the FUNcube_Parser decodes a WOD sample, THE FUNcube_Parser SHALL include both the calibrated engineering value and the raw integer value for each field
3. WHEN the FUNcube_Parser decodes a WOD sample, THE FUNcube_Parser SHALL include the unit label for each calibrated value
4. FOR ALL valid WOD samples, recomputing raw × scale + bias from the raw field value SHALL produce a result equal to the calibrated value within floating-point tolerance of 1e-6 (round-trip property)

### Requirement 5: Backward-Compatible Realtime Parsing

**User Story:** As a ground station operator, I want the existing realtime telemetry parsing to continue working unchanged, so that adding WOD support does not break current functionality.

#### Acceptance Criteria

1. WHEN the FUNcube_Parser receives a 256-byte frame, THE FUNcube_Parser SHALL decode the realtime block (skipping the frame type byte) and return it under the "values" and "raw_fields" keys as before
2. WHEN the FUNcube_Parser receives a non-WOD frame (frame type outside 0–11), THE FUNcube_Parser SHALL return a result with the same structure as the current parser output, with no "wod_samples" key
3. IF the FUNcube_Parser receives a frame that is not 256 bytes, THEN THE FUNcube_Parser SHALL return an error result indicating the unexpected frame length, consistent with existing behavior
4. THE FUNcube_Parser SHALL preserve all existing realtime field names, calibration formulas, and units without modification

### Requirement 6: Parse Result Structure for WOD Frames

**User Story:** As a ground station operator, I want WOD data to be included in the parse result in a structured format, so that the frontend can display both realtime and historical data.

#### Acceptance Criteria

1. WHEN the FUNcube_Parser parses a WOD frame, THE FUNcube_Parser SHALL return a result dictionary containing "format" set to "funcube", "values" with realtime fields, "raw_fields" with realtime raw values, "frame_type" with the integer frame type, and "wod_samples" with the list of decoded WOD sample dictionaries
2. WHEN the FUNcube_Parser returns WOD samples, THE FUNcube_Parser SHALL structure each sample as a dictionary with field names mapped to objects containing "value" (calibrated) and "unit" keys, plus a "raw" key with the unscaled integer
3. THE FUNcube_Parser SHALL set the "format" field to "funcube" for both WOD and non-WOD frames

### Requirement 7: Telemetry Parser Pipeline Compatibility

**User Story:** As a ground station operator, I want WOD frames to flow through the existing TelemetryParser pipeline without changes to routing or registration, so that WOD parsing works automatically.

#### Acceptance Criteria

1. THE Telemetry_Parser SHALL continue to route frames with protocol_hint "ao40_fec" and sat_hint "FUNcube-1" or "AO-73" to the FUNcube_Parser without additional registration or routing changes
2. WHEN the FUNcube_Parser returns a result containing "wod_samples", THE Telemetry_Parser SHALL include the complete FUNcube_Parser result in the telemetry output without modification
3. THE Frontend_Telemetry_Viewer SHALL continue to display the "values" and "raw_fields" from the parse result without requiring frontend changes
