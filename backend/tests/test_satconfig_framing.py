# Copyright (c) 2025
#
# Tests for SatelliteConfigService._map_framing() and
# DecoderConfigService._detect_framing() — AO-40 FEC support.

"""
Tests for framing mapping and detection changes (AO-73 telemetry decoder feature).

Run with:  PYTHONPATH=gr-satellites/python ALEMBIC_CONTEXT=1 \
           pytest tests/test_satconfig_framing.py -v --override-ini="addopts="

If gr-satellites is not on PYTHONPATH, a lightweight stub is injected so the
pure-Python methods under test can still be exercised.
"""

import sys
import types
from unittest.mock import MagicMock

import pytest

# If gr-satellites isn't importable, provide a minimal stub so that
# SatelliteConfigService (which imports satellites.satyaml.satyaml.SatYAML
# at module level) can still be loaded for testing its pure-Python helpers.
if "satellites" not in sys.modules:
    try:
        import satellites  # noqa: F401
    except ImportError:
        _sat_stub = types.ModuleType("satellites")
        _sat_stub.satyaml = types.ModuleType("satellites.satyaml")
        _sat_stub.satyaml.satyaml = types.ModuleType("satellites.satyaml.satyaml")
        _sat_stub.satyaml.satyaml.SatYAML = MagicMock()
        sys.modules["satellites"] = _sat_stub
        sys.modules["satellites.satyaml"] = _sat_stub.satyaml
        sys.modules["satellites.satyaml.satyaml"] = _sat_stub.satyaml.satyaml

from satconfig.config import SatelliteConfigService
from pipeline.config.decoderconfigservice import DecoderConfigService


class TestMapFraming:
    """Tests for SatelliteConfigService._map_framing()."""

    def setup_method(self):
        self.service = SatelliteConfigService.__new__(SatelliteConfigService)

    # --- AO-40 FEC mappings (Requirements 2.1, 2.2) ---

    def test_ao40_fec_maps_to_ao40_fec(self):
        """AO-40 FEC should map to ao40_fec, not ax25."""
        assert self.service._map_framing("AO-40 FEC") == "ao40_fec"

    def test_ao40_fec_short_maps_to_ao40_fec_short(self):
        """AO-40 FEC short should map to ao40_fec_short, not ax25."""
        assert self.service._map_framing("AO-40 FEC short") == "ao40_fec_short"

    # --- Existing mappings preserved (Requirement 2.3) ---

    @pytest.mark.parametrize(
        "gr_sat_framing, expected",
        [
            ("USP", "usp"),
            ("AX.25", "ax25"),
            ("AX.25 G3RUH", "ax25"),
            ("GEOSCAN", "geoscan"),
            ("CCSDS Concatenated", "ax25"),
            ("CCSDS Reed-Solomon", "ax25"),
            ("CCSDS Uncoded", "ax25"),
            ("NGHam", "ax25"),
            ("NGHam no Reed Solomon", "ax25"),
        ],
    )
    def test_existing_mappings_preserved(self, gr_sat_framing, expected):
        """All pre-existing framing mappings must remain unchanged."""
        assert self.service._map_framing(gr_sat_framing) == expected

    def test_unknown_framing_defaults_to_ax25(self):
        """Unknown framing strings should default to ax25."""
        assert self.service._map_framing("SomeUnknownFraming") == "ax25"


class TestDetectFraming:
    """Tests for DecoderConfigService._detect_framing()."""

    def setup_method(self):
        self.service = DecoderConfigService.__new__(DecoderConfigService)

    # --- AO-40 / FUNCUBE detection (Requirements 6.1, 6.2) ---

    def test_ao40_in_description_returns_ao40_fec(self):
        assert self.service._detect_framing("", "AO-40 FEC telemetry") == "ao40_fec"

    def test_ao40_in_description_case_insensitive(self):
        assert self.service._detect_framing("", "ao-40 fec beacon") == "ao40_fec"

    def test_funcube_in_description_returns_ao40_fec(self):
        assert self.service._detect_framing("", "FUNcube telemetry downlink") == "ao40_fec"

    def test_funcube_in_description_case_insensitive(self):
        assert self.service._detect_framing("", "funcube-1 beacon") == "ao40_fec"

    def test_ao40_in_mode_returns_ao40_fec(self):
        assert self.service._detect_framing("AO-40 FEC", "") == "ao40_fec"

    def test_funcube_in_mode_returns_ao40_fec(self):
        assert self.service._detect_framing("FUNCUBE", "") == "ao40_fec"

    # --- Existing detection preserved (Requirement 6.3) ---

    @pytest.mark.parametrize(
        "mode, description, expected",
        [
            ("", "GEOSCAN telemetry", "geoscan"),
            ("GEOSCAN", "", "geoscan"),
            ("", "USP protocol", "usp"),
            ("USP", "", "usp"),
            ("", "DOKA frame", "doka"),
            ("DOKA", "", "doka"),
            ("", "CCSDS packet", "doka"),
            ("", "G3RUH modulation", "ax25"),
            ("", "APRS beacon", "ax25"),
            ("", "AX.25 frame", "ax25"),
            ("AX.25", "", "ax25"),
            ("AX25", "", "ax25"),
        ],
    )
    def test_existing_detection_preserved(self, mode, description, expected):
        """All pre-existing framing detection patterns must remain unchanged."""
        assert self.service._detect_framing(mode, description) == expected

    def test_empty_strings_default_to_ax25(self):
        """Empty mode and description should default to ax25."""
        assert self.service._detect_framing("", "") == "ax25"

    # --- Priority: AO-40 should match before G3RUH/APRS ---

    def test_ao40_takes_priority_over_later_checks(self):
        """AO-40 detection should fire before G3RUH/AX.25 checks."""
        assert self.service._detect_framing("", "AO-40 FEC with G3RUH") == "ao40_fec"
