"""Regression tests for captured wireless-receiver HID reports."""

from __future__ import annotations

import threading
import unittest
from unittest import mock

from batteryapp import vendor_hid


def _native11_frame(level: int, charge: int = 0, flags: int = 0x01) -> bytes:
    payload = bytes(
        [
            0x06,
            0x37,
            0x38,
            0x18,
            0x10,
            0x00,
            0x00,
            0x00,
            0x00,
            flags,
            level,
            charge,
            0x00,
        ]
    )
    return b"\x11" + bytes(byte ^ 0xFF for byte in payload)


COMPX_CAPTURED_REPLY = bytes.fromhex("134A0100026101000000000000000000000000C2")
COMPX_CAPTURED_CHARGING_REPLY = bytes.fromhex(
    "134A0100026410000000000000000000000000D4"
)
INPHIC_CAPTURED_REPLY = bytes.fromhex(
    "001000010B4A3331358501150100560100000000000000000000000000000000D6"
)


def _xctech_checksum(frame: bytearray, report_id: bool = False) -> None:
    start = 5 if report_id else 4
    checksum = 32 if report_id else 31
    frame[checksum] = sum(frame[start:checksum]) & 0xFF


_unknown_model_reply = bytearray(
    bytes.fromhex("1000010b000000000000000100490100") + bytes(16)
)
_xctech_checksum(_unknown_model_reply)
XCTECH_UNKNOWN_MODEL_REPLY = bytes(_unknown_model_reply)


def _xctech_frame(
    level: int, device_id: bytes = b"M220", charging: bool = False
) -> bytes:
    frame = bytearray(33)
    frame[:5] = b"\x00\x10\x00\x01\x0b"
    frame[5:9] = device_id
    frame[9:13] = bytes([0x85, 0x01, 0x15, 0x01])
    frame[13] = int(charging)
    frame[14] = level
    frame[15] = 0x01
    _xctech_checksum(frame, report_id=True)
    return bytes(frame)


class MchoseParserTests(unittest.TestCase):
    def test_native11(self):
        reading = vendor_hid.parse_mchose_native11(_native11_frame(85, 0))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 85)
        self.assertFalse(reading.charging)

    def test_native11_charging(self):
        reading = vendor_hid.parse_mchose_native11(_native11_frame(42, 1))
        self.assertEqual(reading.level, 42)
        self.assertTrue(reading.charging)

    def test_native11_rejects_sleeping_mouse(self):
        self.assertIsNone(vendor_hid.parse_mchose_native11(_native11_frame(85, 0, 0x06)))

    def test_native11_rejects_wrong_command(self):
        frame = bytearray(_native11_frame(85))
        frame[1] ^= 0xFF  # ломаем command 0x06
        self.assertIsNone(vendor_hid.parse_mchose_native11(bytes(frame)))

    def test_hub13_g87_keyboard(self):
        frame = bytes([0x13, 0x4A, 0x01, 0x00, 0x02, 0x34, 0x01])
        reading = vendor_hid.parse_mchose_hub(frame, 0x13)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 52)
        self.assertTrue(reading.charging)

    def test_hub13_charging(self):
        frame = bytes([0x13, 0x4A, 0x01, 0x00, 0x02, 0x64, 0x01])
        reading = vendor_hid.parse_mchose_hub(frame, 0x13)
        self.assertEqual(reading.level, 100)
        self.assertTrue(reading.charging)

    def test_hub_ilt_packet(self):
        # command=10, type=5 через три байта, затем процент и статус.
        frame = bytes([0x13, 0x0A, 0x00, 0x00, 0x00, 0x05, 0x50, 0x10])
        reading = vendor_hid.parse_mchose_hub(frame, 0x13)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 0x50)

    def test_gmouse(self):
        frame = bytes([0xAA, 0x30, 0, 0, 0, 0, 0, 0, 0x55, 0x01])
        reading = vendor_hid.parse_mchose_gmouse(frame)
        self.assertEqual(reading.level, 85)
        self.assertTrue(reading.charging)

    def test_a5(self):
        frame = bytearray(65)
        frame[7] = 0x01
        frame[8] = 42
        reading = vendor_hid.parse_mchose_a5(bytes(frame))
        self.assertEqual(reading.level, 42)
        self.assertTrue(reading.charging)

    def test_newmouse(self):
        frame = bytearray(32)
        frame[0] = 0x4D
        frame[4] = 0x00
        frame[5] = 0x09
        frame[8] = 0x37
        frame[9] = 0x38
        frame[10] = 0x18
        frame[11] = 0x10
        frame[19] = 0x00
        frame[20] = 77
        reading = vendor_hid.parse_mchose_newmouse(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 77)


class AjazzParserTests(unittest.TestCase):
    def test_status(self):
        reading = vendor_hid.parse_ajazz_status(
            bytes([0x05, 0x00, 0x00, 0x64, 0x01, 0x01, 0x01, 0x02])
        )
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 100)

    def test_status_charging(self):
        reading = vendor_hid.parse_ajazz_status(
            bytes([0x05, 0x00, 0x00, 0x40, 0x01, 0x00, 0x01, 0x02])
        )
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 64)
        self.assertTrue(reading.charging)

    def test_modern_event_bare_charging_and_offline(self):
        charging = vendor_hid.parse_ajazz_event(bytes([0xC0, 0x01, 0xFF, 0x01]))
        self.assertIsNotNone(charging)
        self.assertTrue(charging.charging)
        self.assertIsNone(charging.level)

        offline = vendor_hid.parse_ajazz_event(bytes([0xC0, 0x00, 0x00, 0x00]))
        self.assertIsNotNone(offline)
        self.assertFalse(offline.online)

    def test_zero_is_not_a_level(self):
        self.assertIsNone(
            vendor_hid.parse_ajazz_status(
                bytes([0x05, 0x00, 0x00, 0x00, 0x01, 0x01, 0x01, 0x02])
            )
        )

    def test_rejects_reconnect_garbage(self):
        self.assertIsNone(
            vendor_hid.parse_ajazz_status(bytes([0x05, 0xAD, 0x04, 0x01, 0x00]))
        )

    def test_bare_frame_without_report_id(self):
        reading = vendor_hid.parse_ajazz_status(bytes([0x00, 0x00, 0x50, 0x01]))
        self.assertEqual(reading.level, 0x50)

    def test_shared_dongle_frame(self):
        frame = bytes([0x05, 0x01, 0x00, 0x64, 0x00, 0x00, 0x01, 0x02, 0x00, 0x00])
        reading = vendor_hid.parse_ajazz_status(frame)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 100)

    def test_shared_dongle_offline_is_rejected(self):
        frame = bytes([0x05, 0x01, 0x00, 0x64, 0x00, 0x01, 0x01, 0x02, 0x00, 0x00])
        self.assertIsNone(vendor_hid.parse_ajazz_status(frame))

    def test_modern_aj139(self):
        frame = bytearray(65)
        frame[0] = 0x00
        frame[1] = 0x10
        frame[3] = 0x01
        frame[4] = 0x0B
        frame[5:9] = b"M129"
        frame[13] = 0x01
        frame[14] = 88
        reading = vendor_hid.parse_ajazz_modern(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 88)
        self.assertTrue(reading.charging)

    def test_modern_requires_model(self):
        frame = bytearray(65)
        frame[1] = 0x10
        frame[3] = 0x01
        frame[4] = 0x0B
        frame[5:9] = b"XXXX"
        frame[14] = 88
        self.assertIsNone(vendor_hid.parse_ajazz_modern(bytes(frame)))

    def test_modern_event(self):
        reading = vendor_hid.parse_ajazz_event(bytes([0x00, 0xC0, 0x01, 0x50, 0x01]))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 0x50)
        self.assertTrue(reading.charging)

    def test_legacy_aj139(self):
        frame = bytearray(17)
        frame[0] = 0x09
        frame[1] = 0x04
        frame[5] = 0x02
        frame[6] = 95
        frame[7] = 0x00
        frame[16] = (0x55 - sum(frame[:16])) & 0xFF
        reading = vendor_hid.parse_ajazz_legacy(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 95)
        self.assertFalse(reading.charging)

    def test_legacy_bad_checksum(self):
        frame = bytearray(17)
        frame[0] = 0x09
        frame[1] = 0x04
        frame[5] = 0x02
        frame[6] = 95
        self.assertIsNone(vendor_hid.parse_ajazz_legacy(bytes(frame)))


class SharedReceiverParserTests(unittest.TestCase):
    def test_compx_parses_captured_reply(self):
        reading = vendor_hid.parse_compx_battery(COMPX_CAPTURED_REPLY)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 97)
        self.assertFalse(reading.charging)

    def test_compx_charging_does_not_report_fake_full_level(self):
        reading = vendor_hid.parse_compx_battery(COMPX_CAPTURED_CHARGING_REPLY)
        self.assertIsNotNone(reading)
        self.assertIsNone(reading.level)
        self.assertTrue(reading.charging)

    def test_compx_masks_reply_command_high_bit(self):
        frame = bytearray(COMPX_CAPTURED_REPLY)
        frame[1] |= 0x80
        frame[19] = sum(frame[:19]) & 0xFF
        reading = vendor_hid.parse_compx_battery(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 97)

    def test_compx_rejects_bad_checksum(self):
        frame = bytearray(COMPX_CAPTURED_REPLY)
        frame[19] ^= 0xFF
        self.assertIsNone(vendor_hid.parse_compx_battery(bytes(frame)))

    def test_compx_ignores_unrelated_13_frame(self):
        frame = bytearray(COMPX_CAPTURED_REPLY)
        frame[1] = 0x0A
        frame[19] = sum(frame[:19]) & 0xFF
        self.assertIsNone(vendor_hid.parse_compx_battery(bytes(frame)))

    def test_receiver33_parses_captured_reply(self):
        reading = vendor_hid.parse_xctech_battery(INPHIC_CAPTURED_REPLY)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 86)
        self.assertFalse(reading.charging)
        self.assertEqual(reading.model, "2.4G mouse J315")

    def test_receiver33_parses_capture_without_report_id_prefix(self):
        reading = vendor_hid.parse_xctech_battery(INPHIC_CAPTURED_REPLY[1:])
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 86)
        self.assertEqual(reading.model, "2.4G mouse J315")

    def test_receiver33_parses_valid_reply_without_model_id(self):
        reading = vendor_hid.parse_xctech_battery(XCTECH_UNKNOWN_MODEL_REPLY)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 73)
        self.assertEqual(reading.model, "2.4G mouse")

    def test_receiver33_keeps_level_while_charging(self):
        reading = vendor_hid.parse_xctech_battery(_xctech_frame(75, charging=True))
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 75)
        self.assertTrue(reading.charging)

    def test_receiver33_marks_unlinked_mouse_offline(self):
        frame = bytearray(_xctech_frame(75))
        frame[15] = 0
        _xctech_checksum(frame, report_id=True)
        reading = vendor_hid.parse_xctech_battery(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertIsNone(reading.level)
        self.assertFalse(reading.online)

    def test_receiver33_charging_while_radio_unlinked_stays_online(self):
        frame = bytearray(_xctech_frame(75, charging=True))
        frame[15] = 0
        _xctech_checksum(frame, report_id=True)
        reading = vendor_hid.parse_xctech_battery(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertTrue(reading.online)
        self.assertTrue(reading.charging)
        self.assertEqual(reading.level, 75)

    def test_receiver33_marks_mouse_away_offline(self):
        frame = bytearray(32)
        frame[:2] = b"\x10\x02"
        reading = vendor_hid.parse_xctech_battery(bytes(frame))
        self.assertIsNotNone(reading)
        self.assertIsNone(reading.level)
        self.assertFalse(reading.online)

    def test_receiver33_rejects_bad_checksum(self):
        frame = bytearray(_xctech_frame(75))
        frame[32] ^= 0xFF
        self.assertIsNone(vendor_hid.parse_xctech_battery(bytes(frame)))

    def test_receiver33_rejects_unknown_frame(self):
        self.assertIsNone(vendor_hid.parse_xctech_battery(bytes(33)))


class DeviceClassificationTests(unittest.TestCase):
    def test_compx_receiver_is_not_classified_as_ajazz(self):
        info = {"vendor_id": 0x3554, "product_id": 0xFA09}
        self.assertEqual(vendor_hid._brand(info), "compx")
        self.assertTrue(vendor_hid.is_vendor_handled(info))

    def test_xctech_receiver_is_not_classified_as_ajazz(self):
        info = {"vendor_id": 0x249A, "product_id": 0x5C2F}
        self.assertEqual(vendor_hid._brand(info), "xctech")
        self.assertTrue(vendor_hid.is_vendor_handled(info))

    def test_keyboard_by_product(self):
        infos = [{"product_string": "2.4G Wireless Keyboard", "manufacturer_string": "MCHOSE"}]
        self.assertEqual(vendor_hid._kind_hint(infos), "keyboard")

    def test_mouse_by_product(self):
        infos = [{"product_string": "MCHOSE A7 V2 Ultra", "manufacturer_string": "MCHOSE"}]
        self.assertEqual(vendor_hid._kind_hint(infos), "mouse")

    def test_keyboard_by_usage(self):
        infos = [{"product_string": "Receiver", "usage_page": 0x0001, "usage": 0x0006}]
        self.assertEqual(vendor_hid._kind_hint(infos), "keyboard")

    def test_audio_is_never_handled(self):
        info = {
            "vendor_id": 0x046D,
            "product_id": 0x0ACB,
            "product_string": "G435 Wireless Gaming Headset",
        }
        self.assertFalse(vendor_hid.is_vendor_handled(info))

    def test_attack_shark_is_left_to_core(self):
        self.assertFalse(
            vendor_hid.is_vendor_handled({"vendor_id": 0x1D57, "product_id": 0xFA60})
        )

    def test_rongyuan_keyboard_is_left_to_keyboard_reader(self):
        self.assertFalse(
            vendor_hid.is_vendor_handled(
                {"vendor_id": 0x3151, "product_id": 0x4011}
            )
        )

    def test_ajazz_on_sonix_vid(self):
        self.assertTrue(
            vendor_hid.is_vendor_handled(
                {"vendor_id": 0x3151, "product_id": 0x5007}
            )
        )

    def test_mchose_by_name_with_unknown_vid(self):
        info = {
            "vendor_id": 0x1234,
            "product_id": 0x5678,
            "product_string": "MCHOSE K99 Keyboard",
            "manufacturer_string": "MCHOSE",
        }
        self.assertEqual(vendor_hid._brand(info), "mchose")
        self.assertTrue(vendor_hid.is_vendor_handled(info))

    def test_ajazz_by_name_with_unknown_vid(self):
        info = {
            "vendor_id": 0x1234,
            "product_id": 0x5678,
            "product_string": "AJAZZ AJ159 APEX",
            "manufacturer_string": "AJAZZ",
        }
        self.assertEqual(vendor_hid._brand(info), "ajazz")
        self.assertTrue(vendor_hid.is_vendor_handled(info))

    def test_generic_wireless_mouse_is_probed_but_not_claimed(self):
        info = {
            "vendor_id": 0x1234,
            "product_id": 0x5678,
            "product_string": "2.4G Wireless Mouse",
            "usage_page": 0xFF00,
        }
        self.assertTrue(vendor_hid._is_candidate(info))
        self.assertFalse(vendor_hid.is_vendor_handled(info))

    def test_generic_wireless_keyboard_is_not_probed(self):
        info = {
            "vendor_id": 0x1234,
            "product_id": 0x5678,
            "product_string": "2.4G Wireless Keyboard",
            "usage_page": 0xFF00,
        }
        self.assertFalse(vendor_hid._is_candidate(info))


class _FakeDevice:
    def __init__(
        self,
        frame: bytes,
        opened: list[str],
        path: str,
        read_frame: bytes = b"",
    ):
        self.frame = frame
        self.opened = opened
        self.path = path
        self.read_frame = read_frame
        self.sent: list[bytes] = []
        self.closed = False

    def open_path(self, path) -> None:
        self.opened.append(path)

    def send_feature_report(self, data) -> int:
        self.sent.append(bytes(data))
        return len(data)

    def get_feature_report(self, _report_id, _size):
        return list(self.frame)

    def write(self, data) -> int:
        self.sent.append(bytes(data))
        return len(data)

    def read(self, _size, _timeout):
        return self.read_frame

    def close(self) -> None:
        self.closed = True


class _FakeHid:
    def __init__(self, infos, frame: bytes, opened: list[str], read_frame: bytes = b""):
        self.infos = infos
        self.frame = frame
        self.opened = opened
        self.read_frame = read_frame

    def enumerate(self, *_args, **_kwargs):
        return self.infos

    def device(self):
        return _FakeDevice(self.frame, self.opened, "", self.read_frame)


class _SizeAwareDevice:
    """Устройство, которое отвечает только на «свой» размер отчёта."""

    def __init__(self, frames: dict[int, bytes]):
        self.frames = frames
        self.sent: list[bytes] = []

    def send_feature_report(self, data) -> int:
        self.sent.append(bytes(data))
        return len(data)

    def get_feature_report(self, _report_id, size):
        if size not in self.frames:
            raise OSError(f"wrong report size {size}")
        return list(self.frames[size])

    def write(self, _data) -> int:
        return 0

    def read(self, _size, _timeout):
        return b""

    def close(self) -> None:
        pass


class ReportSizeTests(unittest.TestCase):
    def test_native11_reads_with_same_size_as_query(self):
        frame = _native11_frame(77)
        dev = _SizeAwareDevice({21: frame})
        reading = vendor_hid.read_mchose_native11(dev)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 77)
        self.assertEqual(len(dev.sent[0]), 21)

    def test_hub_reads_with_same_size_as_query(self):
        frame = bytes([0x13, 0x4A, 0x01, 0x00, 0x02, 0x33, 0x00])
        dev = _SizeAwareDevice({21: frame})
        reading = vendor_hid.read_mchose_hub(dev, 0x13)
        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 0x33)


class VendorSourceTests(unittest.TestCase):
    def test_device_key_survives_receiver_path_change(self):
        first = {
            "vendor_id": 0x249A,
            "product_id": 0x5C2F,
            "product_string": "Wireless-Receiver",
            "path": b"old-interface-path",
        }
        after_channel_switch = {
            **first,
            "path": b"new-interface-path",
        }

        self.assertEqual(
            vendor_hid._device_key(first),
            vendor_hid._device_key(after_channel_switch),
        )

    def test_reads_independent_receivers_concurrently(self):
        infos = [
            {
                "vendor_id": 0x3554,
                "product_id": 0xFA09,
                "product_string": "2.4G Wireless Receiver",
                "manufacturer_string": "CX",
                "path": b"compx",
                "usage_page": 0xFF02,
                "usage": 0x0002,
            },
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "manufacturer_string": "XCTECH",
                "path": b"xctech",
                "interface_number": 2,
                "usage_page": 0x0001,
                "usage": 0x0000,
            },
        ]
        fake = _FakeHid(infos, b"", [])
        source = vendor_hid.VendorHidSource()
        barrier = threading.Barrier(2)

        def read_group(_key, _group):
            barrier.wait(timeout=2)
            return vendor_hid.Reading(80)

        with (
            mock.patch.object(vendor_hid, "hid", fake),
            mock.patch.object(source, "_read_group", side_effect=read_group),
        ):
            states = source.poll()

        self.assertEqual(len(states), 2)

    def test_cached_protocol_retries_only_the_known_interface(self):
        opened: list[str] = []
        group = [
            {
                "vendor_id": 0x248A,
                "product_id": 0x1234,
                "product_string": "AJAZZ Wireless Receiver",
                "path": b"other-interface",
                "usage_page": 0xFF00,
                "interface_number": 0,
            },
            {
                "vendor_id": 0x248A,
                "product_id": 0x1234,
                "product_string": "AJAZZ Wireless Receiver",
                "path": b"working-interface",
                "usage_page": 0xFF00,
                "interface_number": 1,
            },
        ]
        fake = _FakeHid([], b"", opened)
        source = vendor_hid.VendorHidSource()
        key = vendor_hid._group_key(group[0])
        source._protocol_cache[key] = (b"working-interface", "known-protocol")
        fallback = mock.Mock()
        with (
            mock.patch.object(vendor_hid, "hid", fake),
            mock.patch.object(
                vendor_hid,
                "_protocols_for",
                return_value=[
                    ("known-protocol", lambda _dev: vendor_hid.Reading(82)),
                    ("fallback-protocol", fallback),
                ],
            ),
        ):
            reading = source._read_group(key, group)

        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 82)
        self.assertEqual(opened, [b"working-interface"])
        fallback.assert_not_called()

    def test_cached_protocol_miss_invalidates_cache_and_falls_back(self):
        opened: list[str] = []
        group = [
            {
                "vendor_id": 0x248A,
                "product_id": 0x1234,
                "product_string": "AJAZZ Wireless Receiver",
                "path": b"other-interface",
                "usage_page": 0xFF00,
                "interface_number": 0,
            },
            {
                "vendor_id": 0x248A,
                "product_id": 0x1234,
                "product_string": "AJAZZ Wireless Receiver",
                "path": b"working-interface",
                "usage_page": 0xFF00,
                "interface_number": 1,
            },
        ]
        fake = _FakeHid([], b"", opened)
        source = vendor_hid.VendorHidSource()
        key = vendor_hid._group_key(group[0])
        source._protocol_cache[key] = (b"working-interface", "stale-protocol")
        with (
            mock.patch.object(vendor_hid, "hid", fake),
            mock.patch.object(
                vendor_hid,
                "_protocols_for",
                side_effect=lambda info, _kind, _brand: (
                    [("stale-protocol", lambda _dev: None)]
                    if info["path"] == b"working-interface"
                    else [("fallback-protocol", lambda _dev: vendor_hid.Reading(75))]
                ),
            ),
        ):
            reading = source._read_group(key, group)

        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 75)
        self.assertEqual(
            source._protocol_cache[key],
            (b"other-interface", "fallback-protocol"),
        )

    def test_reads_compx_only_from_vendor_interface(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x3554,
                "product_id": 0xFA09,
                "product_string": "2.4G Wireless Receiver",
                "manufacturer_string": "CX",
                "path": b"compx-keyboard",
                "interface_number": 1,
                "usage_page": 0xFF02,
                "usage": 0x0002,
            },
            {
                "vendor_id": 0x3554,
                "product_id": 0xFA09,
                "product_string": "2.4G Wireless Receiver",
                "manufacturer_string": "CX",
                "path": b"compx-standard-keyboard",
                "interface_number": 0,
                "usage_page": 0x0001,
                "usage": 0x0006,
            },
        ]
        fake = _FakeHid(infos, b"", opened, COMPX_CAPTURED_REPLY)
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            states = source.poll()

        self.assertEqual(len(states), 1)
        self.assertEqual(states[0]["level"], 97)
        self.assertEqual(opened, [b"compx-keyboard"])

    def test_receiver33_uses_reported_interface_2_not_mouse_collection(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "manufacturer_string": "XCTECH",
                "path": b"xctech-keyboard",
                "interface_number": 1,
                "usage_page": 0x0001,
                "usage": 0x0006,
            },
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "manufacturer_string": "XCTECH",
                "path": b"xctech-report-interface",
                "interface_number": 2,
                "usage_page": 0x0001,
                "usage": 0x0000,
            },
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "manufacturer_string": "XCTECH",
                "path": b"xctech-mouse",
                "interface_number": 0,
                "usage_page": 0x0001,
                "usage": 0x0002,
            },
        ]
        fake = _FakeHid(infos, b"", opened, XCTECH_UNKNOWN_MODEL_REPLY)
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            states = source.poll()

        self.assertEqual(len(states), 1)
        self.assertEqual(states[0]["level"], 73)
        self.assertEqual(states[0]["model"], "2.4G mouse")
        self.assertEqual(opened, [b"xctech-report-interface"])

    def test_receiver33_exposes_mouse_away_as_offline_state(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "manufacturer_string": "XCTECH",
                "path": b"xctech-report-interface",
                "interface_number": 2,
                "usage_page": 0x0001,
                "usage": 0x0000,
            }
        ]
        away_reply = b"\x10\x02" + bytes(30)
        fake = _FakeHid(infos, b"", opened, XCTECH_UNKNOWN_MODEL_REPLY)
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            states = source.poll()
            self.assertTrue(states[0]["online"])

            fake.read_frame = away_reply
            source._last_scan -= source.MIN_INTERVAL + 1
            states = source.poll()

        self.assertEqual(len(states), 1)
        self.assertFalse(states[0]["online"])
        self.assertIsNone(states[0]["level"])
        self.assertEqual(states[0]["status"], "мышь отключена")

    def test_pending_offline_expires_if_receiver_stops_responding(self):
        source = vendor_hid.VendorHidSource()
        source.OFFLINE_CONFIRMATION = 2.0
        key = "vendor:mouse"
        online = {"key": key, "online": True, "level": 73}
        offline = {
            "key": key,
            "online": False,
            "level": None,
            "status": "мышь отключена",
        }
        source._cache[key] = online

        found = {key: offline}
        source._confirm_offline(found, 100)
        self.assertTrue(found[key]["online"])

        found = {}
        source._confirm_offline(
            found, 100 + source.OFFLINE_CONFIRMATION - 1
        )
        self.assertTrue(found[key]["online"])

        found = {}
        source._confirm_offline(found, 100 + source.OFFLINE_CONFIRMATION)
        self.assertFalse(found[key]["online"])

    def test_online_reply_cancels_pending_offline(self):
        source = vendor_hid.VendorHidSource()
        source.OFFLINE_CONFIRMATION = 2.0
        key = "vendor:mouse"
        online = {"key": key, "online": True, "level": 73}
        offline = {"key": key, "online": False, "level": None}
        source._cache[key] = online

        found = {key: offline}
        source._confirm_offline(found, 100)
        self.assertTrue(found[key]["online"])

        found = {key: online}
        source._confirm_offline(found, 105)
        self.assertTrue(found[key]["online"])
        self.assertNotIn(key, source._pending_offline)

    def test_compx_sends_report_id_and_checksum_in_output_request(self):
        opened: list[str] = []
        dev = _FakeDevice(b"", opened, "", COMPX_CAPTURED_REPLY)
        reading = vendor_hid.read_compx_battery(dev)

        self.assertIsNotNone(reading)
        self.assertEqual(len(dev.sent), 1)
        self.assertEqual(len(dev.sent[0]), 20)
        self.assertEqual(dev.sent[0][:2], b"\x13\x4a")
        self.assertEqual(dev.sent[0][19], 0x5D)

    def test_compx_retries_once_when_first_reply_is_empty(self):
        class DelayedDevice(_FakeDevice):
            def __init__(self):
                super().__init__(b"", [], "", COMPX_CAPTURED_REPLY)
                self.request_count = 0

            def write(self, data) -> int:
                self.request_count += 1
                return super().write(data)

            def read(self, _size, _timeout):
                if self.request_count == 1:
                    return b""
                return self.read_frame

        dev = DelayedDevice()
        with mock.patch.object(
            vendor_hid.time, "monotonic", side_effect=[0, 0, 1.1, 1.1, 1.1]
        ), mock.patch.object(vendor_hid.time, "sleep"):
            reading = vendor_hid.read_compx_battery(dev)

        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 97)
        self.assertEqual(dev.request_count, 2)

    def test_receiver33_sends_read_query(self):
        dev = _FakeDevice(b"", [], "", INPHIC_CAPTURED_REPLY)
        trace: list[str] = []
        reading = vendor_hid.read_xctech_battery(dev, trace)

        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 86)
        self.assertEqual(dev.sent, [bytes([0, 0x10] + [0] * 31)])
        self.assertIn("tx#1=33/33", trace)
        self.assertTrue(any(item.startswith("rx(33)=") for item in trace))
        self.assertIn(
            "decoded=2.4G mouse J315 level=86 charging=False online=True", trace
        )

    def test_receiver33_retries_after_empty_first_read(self):
        class DelayedDevice(_FakeDevice):
            def __init__(self):
                super().__init__(b"", [], "", INPHIC_CAPTURED_REPLY)
                self.request_count = 0

            def write(self, data) -> int:
                self.request_count += 1
                return super().write(data)

            def read(self, _size, _timeout):
                if self.request_count == 1:
                    return b""
                return self.read_frame

        dev = DelayedDevice()
        with mock.patch.object(
            vendor_hid.time, "monotonic", side_effect=[0, 0, 0.7, 0.7, 0.7]
        ), mock.patch.object(vendor_hid.time, "sleep"):
            reading = vendor_hid.read_xctech_battery(dev)

        self.assertIsNotNone(reading)
        self.assertEqual(reading.level, 86)
        self.assertEqual(dev.request_count, 2)

    def test_receiver33_retries_after_stale_offline_reply(self):
        class ReconnectingDevice(_FakeDevice):
            def __init__(self):
                super().__init__(b"", [], "", INPHIC_CAPTURED_REPLY)
                self.request_count = 0

            def write(self, data) -> int:
                self.request_count += 1
                return super().write(data)

            def read(self, _size, _timeout):
                if self.request_count == 1:
                    return b"\x10\x02" + bytes(30)
                return self.read_frame

        dev = ReconnectingDevice()
        with mock.patch.object(vendor_hid.time, "sleep"):
            reading = vendor_hid.read_xctech_battery(dev)

        self.assertIsNotNone(reading)
        self.assertTrue(reading.online)
        self.assertEqual(reading.level, 86)
        self.assertEqual(dev.request_count, 2)

    def test_offline_cached_reading_does_not_lock_protocol_cache(self):
        opened: list[str] = []
        group = [
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "path": b"stale-interface",
                "usage_page": 0x0001,
                "usage": 0x0000,
                "interface_number": 2,
            },
            {
                "vendor_id": 0x249A,
                "product_id": 0x5C2F,
                "product_string": "Wireless-Receiver",
                "path": b"active-interface",
                "usage_page": 0xFF01,
                "usage": 0x0010,
                "interface_number": 2,
            },
        ]
        fake = _FakeHid([], b"", opened)
        source = vendor_hid.VendorHidSource()
        key = vendor_hid._group_key(group[0])
        source._protocol_cache[key] = (b"stale-interface", "xctech-0x10")

        def protocols_for(info, _kind, _brand):
            if info["path"] == b"stale-interface":
                return [
                    (
                        "xctech-0x10",
                        lambda _dev: vendor_hid.Reading(
                            level=None, online=False, status="мышь отключена"
                        ),
                    )
                ]
            return [("xctech-0x10", lambda _dev: vendor_hid.Reading(level=71, online=True))]

        with (
            mock.patch.object(vendor_hid, "hid", fake),
            mock.patch.object(vendor_hid, "_protocols_for", side_effect=protocols_for),
        ):
            reading = source._read_group(key, group)

        self.assertIsNotNone(reading)
        self.assertTrue(reading.online)
        self.assertEqual(reading.level, 71)
        self.assertEqual(source._protocol_cache[key], (b"active-interface", "xctech-0x10"))

    def test_parse_top_level_usage_extracts_vendor_and_standard_usages(self):
        # 1 byte usage page 0x01, usage 0x02, collection 0x01
        self.assertEqual(
            vendor_hid._parse_top_level_usage(bytes.fromhex("05010902a101")),
            (0x0001, 0x0002),
        )
        # 2 byte usage page 0xFF02, usage 0x02, collection 0x01
        self.assertEqual(
            vendor_hid._parse_top_level_usage(bytes.fromhex("0602ff0902a101")),
            (0xFF02, 0x0002),
        )

    def test_reads_mchose_and_skips_audio(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x046D,
                "product_id": 0x0ACB,
                "product_string": "G435 Wireless Gaming Headset",
                "path": b"audio",
                "interface_number": 3,
            },
            {
                "vendor_id": 0x3837,
                "product_id": 0x100B,
                "product_string": "MCHOSE A7 V2 Ultra",
                "path": b"mchose",
                "interface_number": 2,
                "usage_page": 0xFF00,
                "usage": 0x0002,
            },
        ]
        fake = _FakeHid(infos, bytes([0x13, 0x4A, 0x01, 0x00, 0x02, 0x55, 0x01]), opened)
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            states = source.poll()

        self.assertEqual(len(states), 1)
        self.assertEqual(states[0]["level"], 0x55)
        self.assertIn(b"mchose", opened)
        self.assertNotIn(b"audio", opened)

    def test_cache_avoids_second_open(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x248A,
                "product_id": 0x5C2F,
                "product_string": "AJAZZ AJ159",
                "path": b"ajazz",
                "interface_number": 1,
            }
        ]
        fake = _FakeHid(infos, bytes([0x05, 0x00, 0x00, 0x64]), opened)
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            first = source.poll()
            second = source.poll()

        self.assertEqual(first, second)
        self.assertEqual(opened.count(b"ajazz"), 1)

    def test_reads_modern_aj139(self):
        opened: list[str] = []
        frame = bytearray(65)
        frame[1] = 0x10
        frame[3] = 0x01
        frame[4] = 0x0B
        frame[5:9] = b"M129"
        frame[13] = 0x00
        frame[14] = 88
        infos = [
            {
                "vendor_id": 0x248A,
                "product_id": 0x5C2F,
                "product_string": "AJAZZ AJ139 Pro",
                "path": b"aj139",
                "interface_number": 2,
            }
        ]
        fake = _FakeHid(infos, b"", opened, bytes(frame))
        source = vendor_hid.VendorHidSource()
        with mock.patch.object(vendor_hid, "hid", fake):
            states = source.poll()

        self.assertEqual(len(states), 1)
        self.assertEqual(states[0]["level"], 88)

    def test_diagnose_lists_devices(self):
        opened: list[str] = []
        infos = [
            {
                "vendor_id": 0x3837,
                "product_id": 0x100B,
                "product_string": "MCHOSE A7 V2 Ultra",
                "path": b"mchose",
                "interface_number": 2,
            }
        ]
        fake = _FakeHid(infos, bytes([0x13, 0x4A, 0x01, 0x00, 0x02, 0x55, 0x01]), opened)
        with mock.patch.object(vendor_hid, "hid", fake):
            lines = vendor_hid.diagnose()

        self.assertTrue(any("3837:100b" in line for line in lines))
        self.assertTrue(any("85%" in line for line in lines))


if __name__ == "__main__":
    unittest.main()
