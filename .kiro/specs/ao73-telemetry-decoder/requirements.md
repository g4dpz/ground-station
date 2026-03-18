# Requirements Document

## Introduction

This feature adds support for receiving and decoding telemetry from AO-73 (FUNcube-1, NORAD 39444) to the Ground Station application. AO-73 transmits 1200 baud DBPSK telemetry on 145.935 MHz using AO-40 FEC framing (CCSDS convolutional code with Reed-Solomon and interleaving). The existing BPSK decoder supports only AX.25 and DOKA (CCSDS RS) deframers, and the satellite configuration service incorrectly maps "AO-40 FEC" framing to "ax25". This feature adds the missing AO-40 FEC deframer path, fixes the framing mapping, and introduces a FUNcube telemetry parser to decode the 256-byte housekeeping frames into human-readable engineering values (voltages, temperatures, currents).

## Glossary

- **Ground_Station**: The full-stack satellite ground station application (Python backend + React frontend)
- **BPSK_Decoder**: The `BPSKDecoder` class in `backend/demodulators/bpskdecoder.py` that demodulates BPSK/DBPSK signals from raw IQ samples
- **BPSKFlowgraph**: The `BPSKFlowgraph` class that builds and runs GNU Radio flowgraphs for BPSK batch processing
- **Satellite_Config_Service**: The `SatelliteConfigService` class in `backend/satconfig/config.py` that maps gr-satellites YAML framing names to internal decoder framing identifiers
- **Decoder_Config_Service**: The `DecoderConfigService` class in `backend/pipeline/config/decoderconfigservice.py` that resolves decoder parameters from satellite metadata, transmitter info, and overrides
- **Telemetry_Parser**: The `TelemetryParser` class in `backend/telemetry/parser.py` that parses decoded frames into structured telemetry data using pluggable satellite-specific parsers
- **AO40_FEC_Deframer**: The `ao40_fec_deframer` component from the gr-satellites library that performs AO-40 FEC deframing (CCSDS convolutional decoding + Reed-Solomon with interleaving)
- **FUNcube_Telemetry_Parser**: A new satellite-specific parser to be created for decoding AO-73 256-byte housekeeping telemetry frames
- **Frontend_Telemetry_Viewer**: The React component (`TelemetryViewerDialog`) that displays decoded telemetry data in the browser UI

## Requirements

### Requirement 1: AO-40 FEC Deframer Support in BPSK Decoder

**User Story:** As a ground station operator, I want the BPSK decoder to support AO-40 FEC deframing, so that I can decode telemetry from satellites that use AO-40 FEC framing (such as AO-73/FUNcube-1).

#### Acceptance Criteria

1. WHEN the BPSKFlowgraph receives a framing value of "ao40_fec", THE BPSKFlowgraph SHALL instantiate the gr-satellites `ao40_fec_deframer` component as the deframer in the GNU Radio flowgraph
2. WHEN the BPSKFlowgraph uses the ao40_fec deframer, THE BPSKFlowgraph SHALL connect the BPSK demodulator output to the ao40_fec_deframer input and the ao40_fec_deframer "out" message port to the message handler "in" port
3. WHEN the ao40_fec deframer successfully decodes a frame, THE BPSKMessageHandler SHALL forward the raw frame bytes to the packet callback without adding HDLC flag wrapping
4. THE BPSKFlowgraph SHALL log the deframer type as "AO40_FEC" in the batch processing log line when framing is "ao40_fec"

### Requirement 2: Fix AO-40 FEC Framing Mapping in Satellite Config Service

**User Story:** As a ground station operator, I want the satellite configuration service to correctly map "AO-40 FEC" framing from the gr-satellites database, so that satellites using AO-40 FEC are automatically configured with the correct deframer.

#### Acceptance Criteria

1. WHEN the Satellite_Config_Service maps the gr-satellites framing string "AO-40 FEC", THE Satellite_Config_Service SHALL return "ao40_fec" as the internal framing identifier
2. WHEN the Satellite_Config_Service maps the gr-satellites framing string "AO-40 FEC short", THE Satellite_Config_Service SHALL return "ao40_fec_short" as the internal framing identifier
3. THE Satellite_Config_Service SHALL preserve all existing framing mappings for other framing types without modification

### Requirement 3: AO-73 Decoder Configuration Resolution

**User Story:** As a ground station operator, I want AO-73 (NORAD 39444) to be automatically configured with the correct decoder parameters when selected, so that I do not need to manually configure the BPSK decoder settings.

#### Acceptance Criteria

1. WHEN the Decoder_Config_Service resolves configuration for NORAD 39444, THE Decoder_Config_Service SHALL set the baudrate to 1200
2. WHEN the Decoder_Config_Service resolves configuration for NORAD 39444, THE Decoder_Config_Service SHALL set the framing to "ao40_fec"
3. WHEN the Decoder_Config_Service resolves configuration for NORAD 39444, THE Decoder_Config_Service SHALL set differential to true (DBPSK mode)
4. WHEN the Decoder_Config_Service resolves configuration for NORAD 39444, THE Decoder_Config_Service SHALL set the config_source to "satellite_config"

### Requirement 4: FUNcube Telemetry Frame Parser

**User Story:** As a ground station operator, I want decoded AO-73 telemetry frames to be parsed into human-readable engineering values, so that I can monitor the satellite's health and status.

#### Acceptance Criteria

1. WHEN the FUNcube_Telemetry_Parser receives a 256-byte AO-73 telemetry frame, THE FUNcube_Telemetry_Parser SHALL decode the frame into structured telemetry fields containing satellite housekeeping data
2. WHEN the FUNcube_Telemetry_Parser decodes a telemetry frame, THE FUNcube_Telemetry_Parser SHALL extract and convert raw field values into engineering units with appropriate scaling and bias for each field
3. WHEN the FUNcube_Telemetry_Parser decodes a telemetry frame, THE FUNcube_Telemetry_Parser SHALL return a result dictionary containing a "values" key with named telemetry fields and a "raw_fields" key with the unscaled integer values
4. IF the FUNcube_Telemetry_Parser receives a frame that is not 256 bytes, THEN THE FUNcube_Telemetry_Parser SHALL return an error result indicating the unexpected frame length
5. THE FUNcube_Telemetry_Parser SHALL include unit labels (e.g., "V", "°C", "mA") for each converted engineering value
6. FOR ALL valid 256-byte FUNcube telemetry frames, parsing then formatting as a dictionary then parsing the dictionary values back SHALL produce equivalent numeric values within floating-point tolerance (round-trip property)

### Requirement 5: FUNcube Parser Registration in Telemetry Parser

**User Story:** As a ground station operator, I want the FUNcube telemetry parser to be automatically used when AO-73 frames are decoded, so that telemetry is parsed without manual configuration.

#### Acceptance Criteria

1. WHEN the Telemetry_Parser initializes, THE Telemetry_Parser SHALL register the FUNcube_Telemetry_Parser for AO-73 satellite identification (using satellite name hint "FUNcube-1" or "AO-73")
2. WHEN the Telemetry_Parser receives a decoded frame with sat_hint matching "FUNcube-1" or "AO-73" and protocol_hint "ao40_fec", THE Telemetry_Parser SHALL delegate payload parsing to the FUNcube_Telemetry_Parser
3. IF the FUNcube_Telemetry_Parser raises an exception during parsing, THEN THE Telemetry_Parser SHALL fall back to the generic hex/analysis telemetry representation

### Requirement 6: Decoder Config Service Framing Detection for AO-40 FEC

**User Story:** As a ground station operator, I want the decoder config service to detect AO-40 FEC framing from transmitter metadata descriptions, so that satellites with AO-40 FEC are correctly configured even without gr-satellites database entries.

#### Acceptance Criteria

1. WHEN the Decoder_Config_Service detects the string "AO-40" in a transmitter mode or description field, THE Decoder_Config_Service SHALL set the framing to "ao40_fec"
2. WHEN the Decoder_Config_Service detects the string "FUNCUBE" in a transmitter mode or description field, THE Decoder_Config_Service SHALL set the framing to "ao40_fec"
3. THE Decoder_Config_Service SHALL preserve existing framing detection logic for all other framing types without modification

### Requirement 7: Frontend Display of FUNcube Telemetry

**User Story:** As a ground station operator, I want to view decoded FUNcube telemetry values in the web interface, so that I can monitor AO-73 satellite health in real time.

#### Acceptance Criteria

1. WHEN the Frontend_Telemetry_Viewer receives a decoder output containing FUNcube telemetry data with a "values" key, THE Frontend_Telemetry_Viewer SHALL display the named telemetry fields and their engineering values in the Telemetry tab
2. WHEN the Frontend_Telemetry_Viewer displays FUNcube telemetry values, THE Frontend_Telemetry_Viewer SHALL show the unit label next to each value
3. THE Frontend_Telemetry_Viewer SHALL continue to display telemetry from other satellite parsers without modification

### Requirement 8: AO-40 FEC Payload Protocol Identification

**User Story:** As a ground station operator, I want decoded AO-40 FEC frames to be correctly identified with the appropriate protocol hint, so that the telemetry parser can route them to the correct satellite-specific parser.

#### Acceptance Criteria

1. WHEN the BPSK_Decoder processes a frame decoded with "ao40_fec" framing, THE BPSK_Decoder SHALL set the payload protocol hint to "ao40_fec"
2. WHEN the Telemetry_Parser receives a frame with protocol_hint "ao40_fec", THE Telemetry_Parser SHALL treat the frame as a raw payload without attempting AX.25, CSP, or CCSDS header parsing
3. WHEN the Telemetry_Parser receives a frame with protocol_hint "ao40_fec" and a matching satellite hint, THE Telemetry_Parser SHALL delegate to the registered satellite-specific parser for that satellite
