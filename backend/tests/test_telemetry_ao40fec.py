"""
Tests for the ao40_fec protocol path in TelemetryParser.

Covers:
- FUNcubeParser registration under (ao40_fec, FUNcube-1, None) and (ao40_fec, AO-73, None)
- ao40_fec protocol branch routing, result shape, and no header keys
- Parser exception fallback
- Empty / short / non-256-byte payloads
- Unknown sat_hint fallback to raw
"""

import os
import sys

# Ensure backend package is importable
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from unittest.mock import patch, MagicMock
from telemetry.parser import TelemetryParser
from telemetry.parsers.funcube import FUNcubeParser


class TestAo40FecRegistration:
    """Task 5.2 — FUNcubeParser is registered for both satellite names."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_funcube1_key_registered(self):
        assert ("ao40_fec", "FUNcube-1", None) in self.tp.payload_parsers

    def test_ao73_key_registered(self):
        assert ("ao40_fec", "AO-73", None) in self.tp.payload_parsers

    def test_both_keys_same_instance(self):
        p1 = self.tp.payload_parsers[("ao40_fec", "FUNcube-1", None)]
        p2 = self.tp.payload_parsers[("ao40_fec", "AO-73", None)]
        assert p1 is p2
        assert isinstance(p1, FUNcubeParser)


class TestAo40FecProtocolBranch:
    """Task 5.1 — ao40_fec protocol branch in TelemetryParser.parse()."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_256_byte_frame_funcube1(self):
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]
        assert "ao40_fec" in result["parser"]
        assert "telemetry" in result
        assert result["telemetry"]["format"] == "funcube"
        assert result["telemetry"]["frame_type"] == 0

    def test_256_byte_frame_ao73(self):
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="AO-73")
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]

    def test_no_frame_key(self):
        """Property 9: ao40_fec results must NOT contain 'frame' key."""
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert "frame" not in result

    def test_no_headers_key(self):
        """Property 9: ao40_fec results must NOT contain 'headers' key."""
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert "headers" not in result

    def test_raw_section_present(self):
        payload = os.urandom(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="AO-73")
        assert "raw" in result
        assert result["raw"]["packet_hex"] == payload.hex()
        assert result["raw"]["payload_hex"] == payload.hex()
        assert result["raw"]["payload_length"] == 256

    def test_protocol_field(self):
        result = self.tp.parse(bytes(256), protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["protocol"] == "ao40_fec"


class TestAo40FecFallback:
    """Fallback behaviour when parser not found or raises."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_unknown_sat_hint_falls_back_to_raw(self):
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="UNKNOWN-SAT")
        assert result["success"] is True
        assert result["parser"] == "raw"
        assert result["telemetry"]["format"] == "raw"

    def test_no_sat_hint_falls_back_to_raw(self):
        payload = bytes(256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec")
        assert result["success"] is True
        assert result["parser"] == "raw"

    def test_parser_exception_falls_back_gracefully(self):
        """If FUNcubeParser.parse() raises, result should still succeed with raw fallback."""
        payload = bytes(256)
        with patch.object(FUNcubeParser, "parse", side_effect=RuntimeError("boom")):
            result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert result["parser"] == "raw"
        assert result["telemetry"]["format"] == "raw"


class TestAo40FecEdgeCases:
    """Edge cases: non-256-byte frames, empty bytes."""

    def setup_method(self):
        self.tp = TelemetryParser()

    def test_non_256_byte_frame_still_routes(self):
        """Short frame still goes through ao40_fec branch; FUNcubeParser returns error dict."""
        payload = bytes(100)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert "FUNcubeParser" in result["parser"]
        assert "error" in result["telemetry"]

    def test_empty_bytes(self):
        result = self.tp.parse(b"", protocol_hint="ao40_fec", sat_hint="FUNcube-1")
        assert result["success"] is True
        assert "error" in result["telemetry"]

    def test_all_ff_frame(self):
        payload = bytes([0xFF] * 256)
        result = self.tp.parse(payload, protocol_hint="ao40_fec", sat_hint="AO-73")
        assert result["success"] is True
        assert result["telemetry"]["format"] == "funcube"
        assert result["telemetry"]["frame_type"] == 255
        assert len(result["telemetry"]["values"]) > 0
        # Frame type 255 is non-WOD
        assert "wod_samples" not in result["telemetry"]
