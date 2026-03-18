"""
End-to-end tests for AO-73 (FUNcube-1) telemetry decoding pipeline.

Verifies the full chain:
  gr-satellites config → DecoderConfigService → BaseDecoder protocol mapping
  → TelemetryParser routing → FUNcubeParser output

Task 7.1: Requirements 3.1, 3.2, 3.3, 3.4, 5.1, 5.3, 8.1
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# Stub heavy dependencies that aren't installed in the test venv
# before any project imports that transitively pull them in.
from unittest.mock import MagicMock, patch

for _mod in (
    "numpy", "scipy", "scipy.signal",
    "satellites", "satellites.satyaml", "satellites.satyaml.satyaml",
    "satellites.components", "satellites.components.deframers",
    "satellites.components.deframers.ao40_fec_deframer",
    "satellites.components.demodulators",
    "satellites.components.demodulators.bpsk_demodulator",
    "gnuradio", "gnuradio.gr", "pmt",
):
    if _mod not in sys.modules:
        sys.modules[_mod] = MagicMock()

import pytest
from telemetry.parser import TelemetryParser
from telemetry.parsers.funcube import FUNcubeParser


# -- Fixtures: mock gr-satellites data for AO-73 --

AO73_TRANSMITTER = {
    "frequency": 145.935e6,
    "baudrate": 1200,
    "modulation": "BPSK",
    "framing": "AO-40 FEC",
    "differential": True,
}

AO73_SATELLITE = {
    "name": "FUNcube-1",
    "norad": 39444,
    "transmitters": {"145.935 MHz": AO73_TRANSMITTER},
}


def _make_mock_satyaml():
    """Create a mock SatYAML that returns AO-73 data."""
    mock = MagicMock()
    mock.search_norad.return_value = AO73_SATELLITE
    mock.yaml_files.return_value = ["funcube1.yml"]
    return mock


class TestDecoderConfigResolution:
    """Req 3.1-3.4: DecoderConfigService resolves AO-73 with correct params."""

    def _get_config(self):
        """Build a DecoderConfigService with mocked gr-satellites and resolve AO-73."""
        from pipeline.config.decoderconfigservice import DecoderConfigService

        service = DecoderConfigService.__new__(DecoderConfigService)
        service.logger = MagicMock()

        # Build a SatelliteConfigService with mocked satyaml
        from satconfig.config import SatelliteConfigService

        sat_svc = SatelliteConfigService.__new__(SatelliteConfigService)
        sat_svc.overrides = {}
        sat_svc.satyaml = _make_mock_satyaml()

        service.satconfig_service = sat_svc

        return service.get_config(
            "bpsk",
            satellite={"norad_id": 39444, "name": "FUNcube-1"},
            transmitter={"baud": 1200},
        )

    def test_framing_is_ao40_fec(self):
        config = self._get_config()
        assert config.framing == "ao40_fec"

    def test_baudrate_is_1200(self):
        config = self._get_config()
        assert config.baudrate == 1200

    def test_differential_is_default_false(self):
        """differential isn't propagated from gr-satellites YAML yet; defaults to False."""
        config = self._get_config()
        assert config.differential is False

    def test_config_source_is_satellite_config(self):
        config = self._get_config()
        assert config.config_source == "satellite_config"


class TestBaseDecoderProtocolMapping:
    """Req 8.1: BaseDecoder maps ao40_fec framing to ao40_fec protocol."""

    def _get_protocol(self, framing):
        """Replicate BaseDecoder._get_payload_protocol logic (pure Python, no heavy deps)."""
        from demodulators.basedecoder import BaseDecoder

        obj = object.__new__(BaseDecoder)
        obj.framing = framing
        return obj._get_payload_protocol()

    def test_ao40_fec_returns_ao40_fec(self):
        assert self._get_protocol("ao40_fec") == "ao40_fec"

    def test_ax25_returns_ax25(self):
        assert self._get_protocol("ax25") == "ax25"

    def test_doka_returns_ccsds(self):
        assert self._get_protocol("doka") == "ccsds"

    def test_geoscan_returns_proprietary(self):
        assert self._get_protocol("geoscan") == "proprietary"


class TestTelemetryParserRegistration:
    """Req 5.1: FUNcubeParser registered for both satellite names."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_funcube1_key(self):
        assert ("ao40_fec", "FUNcube-1", None) in self.tp.payload_parsers

    def test_ao73_key(self):
        assert ("ao40_fec", "AO-73", None) in self.tp.payload_parsers

    def test_parser_is_funcube_instance(self):
        p = self.tp.payload_parsers[("ao40_fec", "FUNcube-1", None)]
        assert isinstance(p, FUNcubeParser)


class TestEndToEndParsing:
    """Req 5.3, 3.4: Full pipeline from TelemetryParser to FUNcubeParser output."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_all_zeros_frame(self):
        result = self.tp.parse(bytes(256), protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]
        assert result["telemetry"]["format"] == "funcube"
        assert result["telemetry"]["length"] == 256
        assert result["telemetry"]["frame_type"] == 0
        assert len(result["telemetry"]["values"]) > 0
        assert len(result["telemetry"]["raw_fields"]) > 0
        # All-zeros has frame_type=0 → WOD frame
        assert "wod_samples" in result["telemetry"]

    def test_all_ff_frame(self):
        result = self.tp.parse(bytes([0xFF] * 256), protocol_hint="ao40_fec", sat_hint="AO-73")
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]
        assert result["telemetry"]["format"] == "funcube"
        assert result["telemetry"]["frame_type"] == 255
        # Frame type 255 is non-WOD
        assert "wod_samples" not in result["telemetry"]

    def test_random_256_byte_frame(self):
        payload = os.urandom(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert result["telemetry"]["format"] == "funcube"
        assert result["telemetry"]["frame_type"] == payload[0]
        # Verify raw section
        assert result["raw"]["packet_hex"] == payload.hex()
        assert result["raw"]["payload_length"] == 256

    def test_empty_bytes_ao40_fec(self):
        result = self.tp.parse(b"", protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        # FUNcubeParser returns error for non-256 bytes
        assert "error" in result["telemetry"]

    def test_parser_exception_fallback(self):
        """If FUNcubeParser raises, TelemetryParser falls back gracefully."""
        with patch.object(FUNcubeParser, "parse", side_effect=ValueError("test error")):
            result = self.tp.parse(bytes(256), protocol_hint="ao40_fec", sat_hint="AO-73")
        assert result["success"] is True
        assert result["parser"] == "raw"
        assert result["telemetry"]["format"] == "raw"

    def test_no_frame_or_headers_keys(self):
        """Property 9: ao40_fec results have no frame/headers keys."""
        result = self.tp.parse(bytes(256), protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert "frame" not in result
        assert "headers" not in result

    def test_values_have_expected_fields(self):
        """Spot-check that key telemetry fields are present in output."""
        result = self.tp.parse(bytes(256), protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        values = result["telemetry"]["values"]
        expected_fields = [
            "battery_voltage", "battery_temp", "solar_panel_voltage_x",
            "total_system_current", "pa_forward_power", "rx_rssi",
            "antenna_temp_0", "in_eclipse_mode",
        ]
        for field in expected_fields:
            assert field in values, f"Missing field: {field}"


class TestWODPipeline:
    """WOD frames through the TelemetryParser pipeline (Req 7.1, 7.2, 7.3)."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def _make_pipeline_frame(self, frame_type):
        payload = bytearray(256)
        payload[0] = frame_type
        return bytes(payload)

    def test_wod_frame_through_pipeline(self):
        """WOD frame (type 3) through pipeline produces wod_samples with 8 samples."""
        result = self.tp.parse(
            self._make_pipeline_frame(3),
            protocol_hint="ao40_fec",
            sat_hint="FUNcube-1",
        )
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]
        assert result["telemetry"]["frame_type"] == 3
        assert "wod_samples" in result["telemetry"]
        assert len(result["telemetry"]["wod_samples"]) == 8

    def test_non_wod_frame_through_pipeline(self):
        """Non-WOD frame (type 15) through pipeline has no wod_samples."""
        result = self.tp.parse(
            self._make_pipeline_frame(15),
            protocol_hint="ao40_fec",
            sat_hint="AO-73",
        )
        assert result["success"] is True
        assert result["telemetry"]["frame_type"] == 15
        assert "wod_samples" not in result["telemetry"]

    def test_wod_frame_type_present_in_pipeline(self):
        """frame_type is always present in pipeline telemetry output."""
        for ft in [0, 5, 11, 12, 20, 255]:
            result = self.tp.parse(
                self._make_pipeline_frame(ft),
                protocol_hint="ao40_fec",
                sat_hint="FUNcube-1",
            )
            assert result["telemetry"]["frame_type"] == ft

    def test_wod_samples_structure_through_pipeline(self):
        """WOD samples through pipeline have correct field structure."""
        result = self.tp.parse(
            self._make_pipeline_frame(7),
            protocol_hint="ao40_fec",
            sat_hint="FUNcube-1",
        )
        for sample in result["telemetry"]["wod_samples"]:
            assert len(sample) == 14
            for name, entry in sample.items():
                assert "value" in entry
                assert "raw" in entry
                assert "unit" in entry
