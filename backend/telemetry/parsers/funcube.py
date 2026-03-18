"""
FUNcube-1 (AO-73) Telemetry Parser

Parses 256-byte AO-40 FEC telemetry frames into engineering values.
The frame is read as a sequential MSB-first bitstream. Calibration uses
linear scaling, lookup tables, power-law, twos complement, and boolean
strategies derived from the FUNcube Data Warehouse source code.

Reference: fcdw-funcube1-war RealtimeEntity.java / TelemetryEntity.java
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum, auto
from typing import Any, Dict, List, Optional


class CalType(Enum):
    """Calibration strategy for a telemetry field."""
    RAW = auto()           # Unsigned integer, no conversion
    TWOS_COMP = auto()     # 8-bit twos complement signed
    LINEAR = auto()        # raw * scale + bias
    MULTIPLY = auto()      # raw * factor (e.g. bus voltage)
    POWER_LAW = auto()     # coeff * raw ^ exponent
    LOOKUP_SOL = auto()    # SOL_ILLUMINATION lookup (10-bit index)
    LOOKUP_PA_TEMP = auto()   # PA_TEMPS_256 lookup (8-bit index)
    LOOKUP_ANTS_TEMP = auto() # ANTS_TEMPS lookup (8-bit index)
    BOOLEAN = auto()       # Single-bit boolean flag
    SKIP = auto()          # Read bits but don't emit a field


@dataclass(frozen=True)
class Field:
    name: str
    bits: int
    cal: CalType
    unit: Optional[str] = None
    scale: float = 1.0
    bias: float = 0.0
    subsystem: str = ""


# ---------------------------------------------------------------------------
# Lookup tables — ported from TelemetryEntity.java / RealtimeEntity.java
# ---------------------------------------------------------------------------

def _build_sol_illumination() -> List[float]:
    """Build 1024-entry sun sensor ADC-to-voltage lookup table."""
    temp_to_adc = [
        (5, 0), (9, 2.158), (19, 2.477), (23, 2.64), (33, 2.8),
        (50, 2.881), (56, 2.889), (100, 3.04), (133, 3.14), (200, 3.25),
        (265, 3.346), (333, 3.475), (400, 3.58), (467, 3.69), (533, 3.81),
        (600, 3.92), (666, 4.03), (700, 4.079), (732, 4.13), (800, 4.245),
        (866, 4.325), (933, 4.38), (984, 4.42), (992, 4.5319),
        (999, 4.6438), (1007, 4.7557), (1015, 4.8676), (1023, 4.9795),
    ]
    table = [0.0] * 1024
    for i in range(1024):
        if i < 984:
            for j in range(len(temp_to_adc)):
                if i < temp_to_adc[j][0]:
                    cur = temp_to_adc[j]
                    prev = temp_to_adc[j - 1] if j != 0 else (0, 0)
                    adc_diff = cur[0] - prev[0]
                    val_diff = cur[1] - prev[1]
                    increment = val_diff / adc_diff if adc_diff != 0 else 0
                    table[i] = prev[1] + (i - prev[0]) * increment
                    break
        else:
            table[i] = 4.420
    return table


def _build_pa_temps_256() -> List[float]:
    """Build 256-entry PA thermistor ADC-to-temperature lookup table."""
    temp_to_adc = [
        (87.983, float('-inf')), (87.983, 0),
        (55.3, 30.859), (49.6, 35.547), (45.3, 40.234), (41.1, 44.922),
        (37.6, 48.828), (35.7, 50.391), (33.6, 53.516), (30.6, 56.641),
        (27.6, 60.156), (25.1, 62.891), (22.6, 66.016), (20, 68.75),
        (17.6, 71.484), (15.1, 73.828), (12.6, 76.563), (10, 79.297),
        (7.5, 81.25), (5, 83.594), (2.4, 85.938), (0, 87.5),
        (-2.9, 89.844), (-5, 91.016), (-7.5, 92.578), (-10, 94.141),
        (-12.3, 95.313), (-15, 96.484), (-20, 98.438),
        (-22.846, 100), (-22.846, float('inf')),
    ]
    table = [0.0] * 256
    for adc in range(256):
        adc_pct = (100.0 / 256) * adc
        for j in range(len(temp_to_adc)):
            if adc_pct < temp_to_adc[j][1] and j != 0:
                t1 = temp_to_adc[j][0]
                a1 = temp_to_adc[j][1]
                diffa = temp_to_adc[j - 1][1] - a1
                difft = temp_to_adc[j - 1][0] - t1
                table[adc] = ((adc_pct - a1) * (difft / diffa)) + t1 if diffa != 0 else t1
                break
    return table


def _build_ants_temps() -> List[float]:
    """Build 256-entry ISIS antenna thermistor ADC-to-temperature lookup table."""
    temp_to_adc = [
        (-255, -2**31), (-255, 2616), (-50, 2616), (-49, 2607), (-48, 2598),
        (-47, 2589), (-46, 2580), (-45, 2571), (-44, 2562), (-43, 2553),
        (-42, 2543), (-41, 2533), (-40, 2522), (-39, 2512), (-38, 2501),
        (-37, 2491), (-36, 2481), (-35, 2470), (-34, 2460), (-33, 2449),
        (-32, 2439), (-31, 2429), (-30, 2418), (-29, 2408), (-28, 2397),
        (-27, 2387), (-26, 2376), (-25, 2366), (-24, 2355), (-23, 2345),
        (-22, 2334), (-21, 2324), (-20, 2313), (-19, 2302), (-18, 2292),
        (-17, 2281), (-16, 2271), (-15, 2260), (-14, 2250), (-13, 2239),
        (-12, 2228), (-11, 2218), (-10, 2207), (-9, 2197), (-8, 2186),
        (-7, 2175), (-6, 2164), (-5, 2154), (-4, 2143), (-3, 2132),
        (-2, 2122), (-1, 2111), (0, 2100), (1, 2089), (2, 2079),
        (3, 2068), (4, 2057), (5, 2047), (6, 2036), (7, 2025),
        (8, 2014), (9, 2004), (10, 1993), (11, 1982), (12, 1971),
        (13, 1961), (14, 1950), (15, 1939), (16, 1928), (17, 1918),
        (18, 1907), (19, 1896), (20, 1885), (21, 1874), (22, 1864),
        (23, 1853), (24, 1842), (25, 1831), (26, 1820), (27, 1810),
        (28, 1799), (29, 1788), (30, 1777), (31, 1766), (32, 1756),
        (33, 1745), (34, 1734), (35, 1723), (36, 1712), (37, 1701),
        (38, 1690), (39, 1679), (40, 1668), (41, 1657), (42, 1646),
        (43, 1635), (44, 1624), (45, 1613), (46, 1602), (47, 1591),
        (48, 1580), (49, 1569), (50, 1558), (51, 1547), (52, 1536),
        (53, 1525), (54, 1514), (55, 1503), (56, 1492), (57, 1481),
        (58, 1470), (59, 1459), (60, 1448), (61, 1436), (62, 1425),
        (63, 1414), (64, 1403), (65, 1391), (66, 1380), (67, 1369),
        (68, 1358), (69, 1346), (70, 1335), (71, 1324), (72, 1313),
        (73, 1301), (74, 1290), (75, 1279), (76, 1268), (77, 1257),
        (78, 1245), (79, 1234), (80, 1223), (81, 1212), (82, 1201),
        (83, 1189), (84, 1178), (85, 1167), (86, 1155), (87, 1144),
        (88, 1133), (89, 1122), (90, 1110), (91, 1099), (92, 1088),
        (93, 1076), (94, 1065), (95, 1054), (96, 1042), (97, 1031),
        (98, 1020), (99, 1008), (100, 997), (101, 986), (102, 974),
        (103, 963), (104, 951), (105, 940), (106, 929), (107, 917),
        (108, 906), (109, 895), (110, 883), (111, 872), (112, 860),
        (113, 849), (114, 837), (115, 826), (116, 814), (117, 803),
        (118, 791), (119, 780), (120, 769), (121, 757), (122, 745),
        (123, 734), (124, 722), (125, 711), (126, 699), (127, 688),
        (128, 676), (129, 665), (130, 653), (131, 642), (132, 630),
        (133, 618), (134, 607), (135, 595), (136, 584), (137, 572),
        (138, 560), (139, 549), (140, 537), (141, 525), (142, 514),
        (143, 502), (144, 490), (145, 479), (146, 467), (147, 455),
        (148, 443), (149, 432), (150, 420), (255, 420), (255, -2**31),
    ]
    table = [0.0] * 256
    for i in range(256):
        adc = (i * 3300.0) / 255.75
        for j in range(len(temp_to_adc)):
            if j != 0 and adc > temp_to_adc[j][1]:
                t1 = temp_to_adc[j][0]
                a1 = temp_to_adc[j][1]
                diffa = temp_to_adc[j - 1][1] - a1
                difft = temp_to_adc[j - 1][0] - t1
                table[i] = ((adc - a1) * (difft / diffa)) + t1 if diffa != 0 else t1
                break
    return table


# Pre-built lookup tables (module-level, computed once)
SOL_ILLUMINATION = _build_sol_illumination()
PA_TEMPS_256 = _build_pa_temps_256()
ANTS_TEMPS = _build_ants_temps()


# ---------------------------------------------------------------------------
# Realtime telemetry frame layout (from RealtimeEntity.readBinary)
# ---------------------------------------------------------------------------

REALTIME_LAYOUT: List[Field] = [
    # EPS subsystem (16-bit unsigned fields)
    Field("solar_panel_voltage_x", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("solar_panel_voltage_y", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("solar_panel_voltage_z", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("total_photo_current", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("battery_voltage", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("total_system_current", 16, CalType.RAW, "raw", subsystem="EPS"),
    Field("reboot_count", 16, CalType.RAW, "count", subsystem="EPS"),
    Field("eps_software_errors", 16, CalType.RAW, "count", subsystem="EPS"),
    # EPS 8-bit signed temperatures (twos complement)
    Field("boost_converter_temp_1", 8, CalType.TWOS_COMP, "°C", subsystem="EPS"),
    Field("boost_converter_temp_2", 8, CalType.TWOS_COMP, "°C", subsystem="EPS"),
    Field("boost_converter_temp_3", 8, CalType.TWOS_COMP, "°C", subsystem="EPS"),
    Field("battery_temp", 8, CalType.TWOS_COMP, "°C", subsystem="EPS"),
    # EPS 8-bit unsigned
    Field("latchup_count_5v", 8, CalType.RAW, "count", subsystem="EPS"),
    Field("latchup_count_3v3", 8, CalType.RAW, "count", subsystem="EPS"),
    Field("reset_cause", 8, CalType.RAW, None, subsystem="EPS"),
    Field("ppt_mode", 8, CalType.RAW, None, subsystem="EPS"),
    # ASIB subsystem — sun sensors (10-bit, lookup table)
    Field("sun_sensor_x", 10, CalType.LOOKUP_SOL, "V", subsystem="ASIB"),
    Field("sun_sensor_y", 10, CalType.LOOKUP_SOL, "V", subsystem="ASIB"),
    Field("sun_sensor_z", 10, CalType.LOOKUP_SOL, "V", subsystem="ASIB"),
    # ASIB — solar panel temperatures (10-bit, linear)
    Field("solar_panel_temp_x_plus", 10, CalType.LINEAR, "°C", scale=-0.2073, bias=158.239, subsystem="ASIB"),
    Field("solar_panel_temp_x_minus", 10, CalType.LINEAR, "°C", scale=-0.2083, bias=159.227, subsystem="ASIB"),
    Field("solar_panel_temp_y_plus", 10, CalType.LINEAR, "°C", scale=-0.2076, bias=158.656, subsystem="ASIB"),
    Field("solar_panel_temp_y_minus", 10, CalType.LINEAR, "°C", scale=-0.2087, bias=159.045, subsystem="ASIB"),
    # ASIB — bus voltages/current (10-bit)
    Field("bus_voltage_3v3", 10, CalType.MULTIPLY, "mV", scale=4, subsystem="ASIB"),
    Field("bus_current_3v3", 10, CalType.RAW, "raw", subsystem="ASIB"),
    Field("bus_voltage_5v", 10, CalType.MULTIPLY, "mV", scale=6, subsystem="ASIB"),
    # RF subsystem (8-bit fields)
    Field("rx_doppler", 8, CalType.RAW, "raw", subsystem="RF"),
    Field("rx_rssi", 8, CalType.RAW, "raw", subsystem="RF"),
    Field("rx_temperature", 8, CalType.LINEAR, "°C", scale=-0.857, bias=193.672, subsystem="RF"),
    Field("rx_current", 8, CalType.RAW, "raw", subsystem="RF"),
    Field("tx_current_3v3_bus", 8, CalType.RAW, "raw", subsystem="RF"),
    Field("tx_current_5v_bus", 8, CalType.RAW, "raw", subsystem="RF"),
    # PA subsystem (8-bit fields)
    Field("pa_reverse_power", 8, CalType.POWER_LAW, "mW", scale=0.005, bias=2.0629, subsystem="PA"),
    Field("pa_forward_power", 8, CalType.POWER_LAW, "mW", scale=0.005, bias=2.0629, subsystem="PA"),
    Field("pa_board_temperature", 8, CalType.LOOKUP_PA_TEMP, "°C", subsystem="PA"),
    Field("pa_board_current", 8, CalType.LINEAR, "mA", scale=0.5496, bias=2.5425, subsystem="PA"),
    # ANTS subsystem
    Field("antenna_temp_0", 8, CalType.LOOKUP_ANTS_TEMP, "°C", subsystem="ANTS"),
    Field("antenna_temp_1", 8, CalType.LOOKUP_ANTS_TEMP, "°C", subsystem="ANTS"),
    Field("antenna_deployment_0", 1, CalType.BOOLEAN, None, subsystem="ANTS"),
    Field("antenna_deployment_1", 1, CalType.BOOLEAN, None, subsystem="ANTS"),
    Field("antenna_deployment_2", 1, CalType.BOOLEAN, None, subsystem="ANTS"),
    Field("antenna_deployment_3", 1, CalType.BOOLEAN, None, subsystem="ANTS"),
    # Sequence number (24 bits, skipped — already known from frame header)
    Field("_seq_number", 24, CalType.SKIP, None),
    # SW subsystem
    Field("dtmf_command_count", 6, CalType.RAW, "count", subsystem="SW"),
    Field("dtmf_last_command", 5, CalType.RAW, None, subsystem="SW"),
    Field("dtmf_command_success", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_asib", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_eps", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_pa", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_rf", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_imtq", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_ants_bus_b", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("data_valid_ants_bus_a", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("in_eclipse_mode", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("in_safe_mode", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("hardware_abf", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("software_abf", 1, CalType.BOOLEAN, None, subsystem="SW"),
    Field("deployment_wait", 1, CalType.BOOLEAN, None, subsystem="SW"),
]


# ---------------------------------------------------------------------------
# WOD (Whole Orbit Data) field layout — from WholeOrbitDataEntity.java
# 14 fields, all LINEAR calibration, 184 bits per sample
# ---------------------------------------------------------------------------

WOD_LAYOUT: List[Field] = [
    # Chassis/panel temperatures (12-bit)
    Field("black_chassis_temp", 12, CalType.LINEAR, "°C", scale=-0.024, bias=75.244, subsystem="WOD"),
    Field("silver_chassis_temp", 12, CalType.LINEAR, "°C", scale=-0.024, bias=74.750, subsystem="WOD"),
    Field("black_panel_temp", 12, CalType.LINEAR, "°C", scale=-0.024, bias=75.039, subsystem="WOD"),
    Field("silver_panel_temp", 12, CalType.LINEAR, "°C", scale=-0.024, bias=75.987, subsystem="WOD"),
    # Solar panel temperatures (10-bit)
    Field("solar_panel_temp_x_plus", 10, CalType.LINEAR, "°C", scale=-0.2073, bias=158.239, subsystem="WOD"),
    Field("solar_panel_temp_x_minus", 10, CalType.LINEAR, "°C", scale=-0.2073, bias=158.227, subsystem="WOD"),
    Field("solar_panel_temp_y_plus", 10, CalType.LINEAR, "°C", scale=-0.2076, bias=158.656, subsystem="WOD"),
    Field("solar_panel_temp_y_minus", 10, CalType.LINEAR, "°C", scale=-0.2087, bias=159.045, subsystem="WOD"),
    # EPS values (16-bit)
    Field("solar_panel_x_voltage", 16, CalType.LINEAR, "V", scale=0.001, bias=0.0, subsystem="WOD"),
    Field("solar_panel_y_voltage", 16, CalType.LINEAR, "V", scale=0.001, bias=0.0, subsystem="WOD"),
    Field("solar_panel_z_voltage", 16, CalType.LINEAR, "V", scale=0.001, bias=0.0, subsystem="WOD"),
    Field("total_photo_current", 16, CalType.LINEAR, "mA", scale=0.01, bias=0.0, subsystem="WOD"),
    Field("battery_voltage", 16, CalType.LINEAR, "V", scale=0.001, bias=0.0, subsystem="WOD"),
    Field("total_system_current", 16, CalType.LINEAR, "mA", scale=0.01, bias=0.0, subsystem="WOD"),
]


# ---------------------------------------------------------------------------
# Bitstream reader
# ---------------------------------------------------------------------------

class _BitReader:
    """Read fields from a bytes payload as an MSB-first bitstream."""

    def __init__(self, data: bytes):
        # Convert to a binary string for sequential extraction
        # (mirrors the Java convertHexBytePairToBinary + getBitsAsULong approach)
        self._bits = "".join(f"{b:08b}" for b in data)
        self._pos = 0

    def read_uint(self, n: int) -> int:
        """Read *n* bits as an unsigned integer."""
        end = self._pos + n
        if end > len(self._bits):
            raise ValueError(f"Not enough bits: need {n} at pos {self._pos}, have {len(self._bits)}")
        val = int(self._bits[self._pos:end], 2)
        self._pos = end
        return val

    def read_bool(self) -> bool:
        return self.read_uint(1) == 1

    @property
    def pos(self) -> int:
        return self._pos


# ---------------------------------------------------------------------------
# FUNcubeParser
# ---------------------------------------------------------------------------

class FUNcubeParser:
    """
    Parse 256-byte FUNcube-1 (AO-73) realtime telemetry frames.

    Returns a dict compatible with the TelemetryValuesTab frontend:
        {
            "format": "funcube",
            "length": 256,
            "values": {name: {"value": ..., "unit": ...}, ...},
            "raw_fields": {name + "_raw": int, ...},
        }
    """

    FRAME_SIZE = 256

    @staticmethod
    def _twos_complement_8(val: int) -> int:
        """8-bit twos complement (matches Java TelemetryEntity.twosComplement)."""
        if val >= 128:
            return ~val ^ 255
        return val

    @staticmethod
    def _calibrate(field: Field, raw: int) -> Any:
        """Apply calibration to a raw integer value."""
        cal = field.cal
        if cal == CalType.RAW:
            return raw
        elif cal == CalType.TWOS_COMP:
            return FUNcubeParser._twos_complement_8(raw)
        elif cal == CalType.LINEAR:
            return raw * field.scale + field.bias
        elif cal == CalType.MULTIPLY:
            return raw * field.scale
        elif cal == CalType.POWER_LAW:
            # coeff * raw ^ exponent  (field.scale=coeff, field.bias=exponent)
            return field.scale * math.pow(raw, field.bias) if raw > 0 else 0.0
        elif cal == CalType.LOOKUP_SOL:
            idx = min(raw, len(SOL_ILLUMINATION) - 1)
            return SOL_ILLUMINATION[idx]
        elif cal == CalType.LOOKUP_PA_TEMP:
            idx = min(raw, len(PA_TEMPS_256) - 1)
            return PA_TEMPS_256[idx]
        elif cal == CalType.LOOKUP_ANTS_TEMP:
            idx = min(raw, len(ANTS_TEMPS) - 1)
            return ANTS_TEMPS[idx]
        elif cal == CalType.BOOLEAN:
            return bool(raw)
        return raw

    def parse(self, payload: bytes) -> Dict[str, Any]:
        """Parse a FUNcube telemetry frame.

        Args:
            payload: Raw frame bytes (expected 256 bytes).

        Returns:
            Parsed telemetry dict with "values", "raw_fields", and
            "frame_type" keys. WOD frames (types 0–11) also include
            "wod_samples". Returns an error dict if the frame size is wrong.
        """
        if len(payload) != self.FRAME_SIZE:
            return {
                "error": f"Expected {self.FRAME_SIZE} bytes, got {len(payload)}",
                "length": len(payload),
            }

        # Byte 0 is the frame type (per FCDW: hexString.substring(2,...))
        frame_type = payload[0]

        reader = _BitReader(payload)
        # Skip the frame type byte before reading the realtime block
        reader.read_uint(8)

        values: Dict[str, Any] = {}
        raw_fields: Dict[str, int] = {}

        for field in REALTIME_LAYOUT:
            try:
                if field.cal == CalType.BOOLEAN:
                    raw = reader.read_uint(1)
                else:
                    raw = reader.read_uint(field.bits)

                if field.cal == CalType.SKIP:
                    continue

                calibrated = self._calibrate(field, raw)

                # Round floating-point results
                if isinstance(calibrated, float):
                    calibrated = round(calibrated, 4)

                values[field.name] = {"value": calibrated, "unit": field.unit}
                raw_fields[field.name + "_raw"] = raw

            except Exception as e:
                values[field.name] = {"error": str(e)}

        result: Dict[str, Any] = {
            "format": "funcube",
            "length": len(payload),
            "frame_type": frame_type,
            "values": values,
            "raw_fields": raw_fields,
        }

        # WOD frames (types 0–11): extract WOD samples from payload after realtime block
        if 0 <= frame_type <= 11:
            result["wod_samples"] = self._parse_wod_samples(reader)

        return result

    def _parse_wod_samples(self, reader: _BitReader) -> List[Dict[str, Any]]:
        """Extract WOD samples from the remaining bitstream after the realtime block.

        Each sample is 184 bits (14 fields). With 1640 payload bits available
        (bytes 51–255), this yields floor(1640/184) = 8 complete samples.
        """
        remaining_bits = (self.FRAME_SIZE * 8) - reader.pos
        num_samples = remaining_bits // 184
        samples: List[Dict[str, Any]] = []

        for _ in range(num_samples):
            sample: Dict[str, Any] = {}
            try:
                for field in WOD_LAYOUT:
                    raw = reader.read_uint(field.bits)
                    calibrated = self._calibrate(field, raw)
                    if isinstance(calibrated, float):
                        calibrated = round(calibrated, 4)
                    sample[field.name] = {
                        "value": calibrated,
                        "raw": raw,
                        "unit": field.unit,
                    }
            except Exception:
                # Partial sample due to corrupted frame — skip it
                break
            samples.append(sample)

        return samples
