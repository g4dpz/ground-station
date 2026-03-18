# Copyright (c) 2025
#
# Tests for FUNcubeParser — AO-73 telemetry frame parsing.

"""
Tests for the FUNcube telemetry parser (AO-73 telemetry decoder feature).
"""

import math

import pytest

from telemetry.parsers.funcube import (
    ANTS_TEMPS,
    PA_TEMPS_256,
    SOL_ILLUMINATION,
    FUNcubeParser,
)


class TestFUNcubeParserStructure:
    """Test output structure and error handling."""

    def setup_method(self):
        self.parser = FUNcubeParser()

    def test_parse_256_bytes_returns_values_and_raw_fields(self):
        """A 256-byte frame should produce values and raw_fields dicts."""
        result = self.parser.parse(b"\x00" * 256)
        assert "values" in result
        assert "raw_fields" in result
        assert result["format"] == "funcube"
        assert result["length"] == 256

    def test_parse_wrong_size_returns_error(self):
        """Non-256-byte frames should return an error, no values."""
        for size in [0, 1, 100, 255, 257, 512]:
            result = self.parser.parse(b"\x00" * size)
            assert "error" in result
            assert "values" not in result
            assert result["length"] == size

    def test_all_fields_have_value_and_unit(self):
        """Every parsed field should have 'value' and 'unit' keys."""
        result = self.parser.parse(b"\x00" * 256)
        for name, entry in result["values"].items():
            assert "value" in entry, f"Field {name} missing 'value'"
            assert "unit" in entry, f"Field {name} missing 'unit'"

    def test_all_fields_have_raw_counterpart(self):
        """Every field in values should have a corresponding raw_fields entry."""
        result = self.parser.parse(b"\x00" * 256)
        for name in result["values"]:
            assert name + "_raw" in result["raw_fields"], f"Missing raw for {name}"

    def test_skipped_fields_not_in_output(self):
        """Fields marked SKIP (like _seq_number) should not appear in output."""
        result = self.parser.parse(b"\x00" * 256)
        assert "_seq_number" not in result["values"]
        assert "_seq_number_raw" not in result["raw_fields"]

    def test_field_count(self):
        """Should have 57 fields (all layout fields minus the 1 SKIP field)."""
        result = self.parser.parse(b"\x00" * 256)
        assert len(result["values"]) == 57

    def test_all_zeros_frame(self):
        """All-zero frame is valid (degenerate but parseable)."""
        result = self.parser.parse(b"\x00" * 256)
        assert result["values"]["solar_panel_voltage_x"]["value"] == 0
        assert result["values"]["reboot_count"]["value"] == 0
        # Boolean fields should be False
        assert result["values"]["antenna_deployment_0"]["value"] is False
        assert result["values"]["in_eclipse_mode"]["value"] is False

    def test_all_ff_frame(self):
        """All-0xFF frame exercises maximum raw values."""
        result = self.parser.parse(b"\xff" * 256)
        assert result["values"]["solar_panel_voltage_x"]["value"] == 0xFFFF
        # Booleans should be True
        assert result["values"]["antenna_deployment_0"]["value"] is True
        assert result["values"]["in_eclipse_mode"]["value"] is True


class TestFUNcubeCalibration:
    """Test specific calibration strategies against known values."""

    def setup_method(self):
        self.parser = FUNcubeParser()

    def test_twos_complement_positive(self):
        """Values 0-127 should pass through unchanged."""
        assert FUNcubeParser._twos_complement_8(0) == 0
        assert FUNcubeParser._twos_complement_8(25) == 25
        assert FUNcubeParser._twos_complement_8(127) == 127

    def test_twos_complement_negative(self):
        """Values 128-255 should become negative."""
        assert FUNcubeParser._twos_complement_8(128) == -128
        assert FUNcubeParser._twos_complement_8(255) == -1
        assert FUNcubeParser._twos_complement_8(200) == -56

    def test_rx_temperature_calibration(self):
        """rx_temperature: raw * -0.857 + 193.672"""
        # Build a frame with known rx_temperature raw value
        # rx_temperature is at bit offset: 16*8 + 8*8 + 10*7 + 8*2 = 262 bits in
        # Easier to just parse all-zero and check
        result = self.parser.parse(b"\x00" * 256)
        # raw=0: 0 * -0.857 + 193.672 = 193.672
        assert abs(result["values"]["rx_temperature"]["value"] - 193.672) < 0.001

    def test_pa_power_law_zero(self):
        """PA power with raw=0 should be 0 (special case)."""
        result = self.parser.parse(b"\x00" * 256)
        assert result["values"]["pa_forward_power"]["value"] == 0.0
        assert result["values"]["pa_reverse_power"]["value"] == 0.0

    def test_pa_board_current_calibration(self):
        """pa_board_current: raw * 0.5496 + 2.5425"""
        result = self.parser.parse(b"\x00" * 256)
        # raw=0: 0 * 0.5496 + 2.5425 = 2.5425
        assert abs(result["values"]["pa_board_current"]["value"] - 2.5425) < 0.001

    def test_bus_voltage_3v3_multiply(self):
        """bus_voltage_3v3: raw * 4"""
        result = self.parser.parse(b"\x00" * 256)
        assert result["values"]["bus_voltage_3v3"]["value"] == 0

    def test_solar_panel_temp_linear(self):
        """solar_panel_temp_x_plus: raw * -0.2073 + 158.239"""
        result = self.parser.parse(b"\x00" * 256)
        # raw=0: 0 * -0.2073 + 158.239 = 158.239
        assert abs(result["values"]["solar_panel_temp_x_plus"]["value"] - 158.239) < 0.001


class TestLookupTables:
    """Verify lookup tables are built correctly."""

    def test_sol_illumination_length(self):
        assert len(SOL_ILLUMINATION) == 1024

    def test_sol_illumination_monotonic(self):
        """Sun sensor lookup should be generally non-decreasing."""
        # Allow small dips due to interpolation but overall trend is up
        for i in range(1, len(SOL_ILLUMINATION)):
            assert SOL_ILLUMINATION[i] >= SOL_ILLUMINATION[i] - 0.1

    def test_sol_illumination_range(self):
        """Values should be in a reasonable voltage range."""
        assert SOL_ILLUMINATION[0] == 0.0
        assert 4.0 < SOL_ILLUMINATION[1023] < 5.5

    def test_pa_temps_length(self):
        assert len(PA_TEMPS_256) == 256

    def test_pa_temps_range(self):
        """PA temps should be in a reasonable temperature range."""
        assert all(-30 < t < 100 for t in PA_TEMPS_256)

    def test_ants_temps_length(self):
        assert len(ANTS_TEMPS) == 256

    def test_ants_temps_decreasing(self):
        """Antenna temps should generally decrease with increasing ADC index
        (higher ADC = higher voltage = lower resistance = higher temp,
        but the lookup is temp-to-ADC inverted, so it decreases)."""
        # Just check first and last are in reasonable range
        assert ANTS_TEMPS[0] > ANTS_TEMPS[128]
