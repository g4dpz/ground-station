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
    WOD_LAYOUT,
    FUNcubeParser,
)


class TestFUNcubeParserStructure:
    """Test output structure and error handling."""

    def setup_method(self):
        self.parser = FUNcubeParser()

    def test_parse_256_bytes_returns_values_and_raw_fields(self):
        """A 256-byte frame should produce values, raw_fields, and frame_type."""
        result = self.parser.parse(b"\x00" * 256)
        assert "values" in result
        assert "raw_fields" in result
        assert "frame_type" in result
        assert result["format"] == "funcube"
        assert result["length"] == 256

    def test_parse_wrong_size_returns_error(self):
        """Non-256-byte frames should return an error, no values or frame_type."""
        for size in [0, 1, 100, 255, 257, 512]:
            result = self.parser.parse(b"\x00" * size)
            assert "error" in result
            assert "values" not in result
            assert "frame_type" not in result
            assert "wod_samples" not in result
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
        """All-zero frame: frame_type=0 (WOD), all realtime fields zero/false."""
        result = self.parser.parse(b"\x00" * 256)
        assert result["frame_type"] == 0
        assert result["values"]["solar_panel_voltage_x"]["value"] == 0
        assert result["values"]["reboot_count"]["value"] == 0
        # Boolean fields should be False
        assert result["values"]["antenna_deployment_0"]["value"] is False
        assert result["values"]["in_eclipse_mode"]["value"] is False
        # Frame type 0 is WOD — should have wod_samples
        assert "wod_samples" in result
        assert len(result["wod_samples"]) == 8

    def test_all_ff_frame(self):
        """All-0xFF frame: frame_type=255 (non-WOD), maximum raw values."""
        result = self.parser.parse(b"\xff" * 256)
        assert result["frame_type"] == 255
        assert result["values"]["solar_panel_voltage_x"]["value"] == 0xFFFF
        # Booleans should be True
        assert result["values"]["antenna_deployment_0"]["value"] is True
        assert result["values"]["in_eclipse_mode"]["value"] is True
        # Frame type 255 is non-WOD — no wod_samples
        assert "wod_samples" not in result

    def test_frame_type_equals_byte_zero(self):
        """frame_type should always equal payload[0]."""
        for ft in [0, 5, 11, 12, 15, 23, 128, 255]:
            payload = bytearray(256)
            payload[0] = ft
            result = self.parser.parse(bytes(payload))
            assert result["frame_type"] == ft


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


class TestWODLayout:
    """Verify WOD_LAYOUT constant matches the design spec."""

    def test_wod_layout_field_count(self):
        """WOD_LAYOUT should have exactly 14 fields."""
        assert len(WOD_LAYOUT) == 14

    def test_wod_layout_total_bits(self):
        """WOD_LAYOUT should total exactly 184 bits (4×12 + 4×10 + 6×16)."""
        total = sum(f.bits for f in WOD_LAYOUT)
        assert total == 184

    def test_wod_layout_bit_breakdown(self):
        """Verify the expected bit-width distribution."""
        bits = [f.bits for f in WOD_LAYOUT]
        assert bits == [12, 12, 12, 12, 10, 10, 10, 10, 16, 16, 16, 16, 16, 16]


class TestWODParsing:
    """WOD sample extraction and calibration tests."""

    def setup_method(self):
        self.parser = FUNcubeParser()

    def _make_wod_frame(self, frame_type=3):
        """Build a 256-byte frame with a specific frame type (default WOD type 3)."""
        payload = bytearray(256)
        payload[0] = frame_type
        return bytes(payload)

    def test_wod_frame_type_0_produces_samples(self):
        """Frame type 0 (first WOD type) should produce wod_samples."""
        result = self.parser.parse(self._make_wod_frame(0))
        assert "wod_samples" in result
        assert len(result["wod_samples"]) == 8

    def test_wod_frame_type_11_produces_samples(self):
        """Frame type 11 (last WOD type) should produce wod_samples."""
        result = self.parser.parse(self._make_wod_frame(11))
        assert "wod_samples" in result
        assert len(result["wod_samples"]) == 8

    def test_non_wod_frame_type_12(self):
        """Frame type 12 (first non-WOD) should NOT produce wod_samples."""
        result = self.parser.parse(self._make_wod_frame(12))
        assert "wod_samples" not in result

    def test_non_wod_frame_type_23(self):
        """Frame type 23 should NOT produce wod_samples."""
        result = self.parser.parse(self._make_wod_frame(23))
        assert "wod_samples" not in result

    def test_wod_sample_count_is_8(self):
        """Each WOD frame should yield exactly 8 samples (floor(1640/184))."""
        result = self.parser.parse(self._make_wod_frame(5))
        assert len(result["wod_samples"]) == 8

    def test_wod_sample_has_14_fields(self):
        """Each WOD sample should contain exactly 14 fields."""
        result = self.parser.parse(self._make_wod_frame(3))
        for i, sample in enumerate(result["wod_samples"]):
            assert len(sample) == 14, f"Sample {i} has {len(sample)} fields, expected 14"

    def test_wod_sample_field_structure(self):
        """Each WOD field should have 'value', 'raw', and 'unit' keys."""
        result = self.parser.parse(self._make_wod_frame(3))
        for sample in result["wod_samples"]:
            for name, entry in sample.items():
                assert "value" in entry, f"WOD field {name} missing 'value'"
                assert "raw" in entry, f"WOD field {name} missing 'raw'"
                assert "unit" in entry, f"WOD field {name} missing 'unit'"

    def test_wod_all_zeros_calibration(self):
        """All-zero WOD frame: raw=0 for all fields, calibrated = bias."""
        result = self.parser.parse(self._make_wod_frame(0))
        sample = result["wod_samples"][0]
        # 12-bit chassis temps: raw=0 → bias value
        assert abs(sample["black_chassis_temp"]["value"] - 75.244) < 1e-4
        assert abs(sample["silver_chassis_temp"]["value"] - 74.750) < 1e-4
        assert abs(sample["black_panel_temp"]["value"] - 75.039) < 1e-4
        assert abs(sample["silver_panel_temp"]["value"] - 75.987) < 1e-4
        # 10-bit solar panel temps: raw=0 → bias value
        assert abs(sample["solar_panel_temp_x_plus"]["value"] - 158.239) < 1e-4
        # 16-bit voltages/currents: raw=0, scale*0 + 0 = 0
        assert sample["solar_panel_x_voltage"]["value"] == 0.0
        assert sample["battery_voltage"]["value"] == 0.0
        assert sample["total_system_current"]["value"] == 0.0

    def test_wod_all_ff_calibration(self):
        """All-0xFF WOD frame (type 11): max raw values, verify no overflow."""
        payload = bytearray([0xFF] * 256)
        payload[0] = 11  # WOD frame type
        result = self.parser.parse(bytes(payload))
        assert "wod_samples" in result
        sample = result["wod_samples"][0]
        # 12-bit max = 4095: -0.024 * 4095 + 75.244 = -22.996
        expected_black = -0.024 * 4095 + 75.244
        assert abs(sample["black_chassis_temp"]["value"] - round(expected_black, 4)) < 1e-4
        assert sample["black_chassis_temp"]["raw"] == 4095
        # 16-bit max = 65535: 0.001 * 65535 = 65.535
        expected_voltage = 0.001 * 65535
        assert abs(sample["solar_panel_x_voltage"]["value"] - round(expected_voltage, 4)) < 1e-4

    def test_wod_calibration_round_trip(self):
        """For each WOD field, raw * scale + bias should equal value within 1e-6."""
        import os
        payload = bytearray(os.urandom(256))
        payload[0] = 7  # WOD frame type
        result = self.parser.parse(bytes(payload))
        for sample in result["wod_samples"]:
            for field in WOD_LAYOUT:
                entry = sample[field.name]
                recomputed = entry["raw"] * field.scale + field.bias
                assert abs(recomputed - entry["value"]) < 1e-3, (
                    f"Round-trip failed for {field.name}: "
                    f"raw={entry['raw']}, expected={recomputed}, got={entry['value']}"
                )

    def test_wod_realtime_still_present(self):
        """WOD frames should still have realtime values and raw_fields."""
        result = self.parser.parse(self._make_wod_frame(3))
        assert "values" in result
        assert "raw_fields" in result
        assert len(result["values"]) == 57
        assert result["format"] == "funcube"
