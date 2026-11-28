"""影音试音许可与供电核验测试。

覆盖：
1. 备注嵌文字展位号的核验绕过修复（"展位BOOT-B01需复查供电"）
2. 归属清晰时签发可追溯试音许可（专用回路）
3. 重投不多发许可（幂等）
4. 归属冲突（A01/B01 更正待核实）时不能发新调试许可
5. 持原许可继续办理仍允许试音
6. 历史已办回执保留所用回路
7. 用电配置工作台的回路追溯视角
8. 更正登记留痕与校验
"""
import sys
import unittest

import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.services import service_for, sound_test
from app.store import store


def register_device(remark: str, model: str = "测试音箱") -> dict:
    """登记一台影音设备并返回条目。"""
    svc = service_for("audio_visual")
    entry, errors = svc.create_entry({
        "设备型号": model,
        "安装位置": "展位左侧",
        "信号线路": "XLR平衡线",
        "调试试音": "待试音",
        "登记编号": "",
        "负责人": "吴影音",
        "生效版本": "v1.0",
        "备注说明": remark,
    })
    assert entry is not None, f"登记失败: {errors}"
    return entry


class TestBoothRefExtraction(unittest.TestCase):
    """展位号提取：嵌在文字里的展位号也必须识别。"""

    def test_embedded_booth_ref_extracted(self):
        """"展位BOOT-B01需复查供电" 应提取出 BOOT-B01（旧实现会漏掉）。"""
        self.assertEqual(sound_test.extract_booth_refs("展位BOOT-B01需复查供电"), ["BOOT-B01"])

    def test_multiple_refs_detected(self):
        """同时填写 A01 和 B01 应提取两个展位。"""
        refs = sound_test.extract_booth_refs("BOOT-A01 与 BOOT-B01 归属更正")
        self.assertEqual(refs, ["BOOT-A01", "BOOT-B01"])

    def test_no_ref_returns_empty(self):
        self.assertEqual(sound_test.extract_booth_refs("无展位信息"), [])


class TestDebugBypassFixed(unittest.TestCase):
    """原始缺陷：备注"展位BOOT-B01需复查供电"调试时跳过回路检查。"""

    def setUp(self):
        self.device = register_device("展位BOOT-B01需复查供电")

    def test_registration_allowed_because_booth_exists(self):
        """BOOT-B01 已登记，设备登记本身应通过。"""
        self.assertIsNotNone(self.device.get("id"))

    def test_debug_rejected_because_b01_has_no_verified_circuit(self):
        """BOOT-B01 没有已核验回路，调试设备必须被拒绝（修复前会错误放行）。"""
        svc = service_for("audio_visual")
        entry, message = svc.run_action(self.device["id"], "调试设备")
        self.assertIsNone(entry, "BOOT-B01 无已核验回路，不应允许调试试音")
        self.assertIn("BOOT-B01", message)
        self.assertIn("回路", message)

    def test_validate_action_consistent(self):
        svc = service_for("audio_visual")
        allowed, reason = svc.validate_action(self.device["id"], "调试设备")
        self.assertFalse(allowed)
        self.assertIn("BOOT-B01", reason)

    def test_no_permit_issued_on_reject(self):
        self.assertEqual(sound_test.permits_for_device(self.device["id"]), [])


class TestPermitIssuance(unittest.TestCase):
    """归属清晰 + 本展位已核验回路 → 签发可追溯试音许可。"""

    def setUp(self):
        self.svc = service_for("audio_visual")
        self.device = register_device("BOOT-A01 备用音箱")

    def test_issue_permit_covers_dedicated_circuit(self):
        """许可应关联 BOOT-A01 的专用（设备）回路 ELEC-A01-2。"""
        entry, message = self.svc.run_action(self.device["id"], "调试设备")
        self.assertIsNotNone(entry, f"调试应成功: {message}")
        receipt = sound_test.sound_test_receipt(self.device["id"])
        self.assertEqual(receipt["permit_count"], 1)
        permit = receipt["permits"][0]
        self.assertEqual(permit["booth_no"], "BOOT-A01")
        self.assertEqual(permit["circuits"], ["ELEC-A01-2"])
        self.assertIn(permit["permit_no"], message)

    def test_resubmit_does_not_duplicate_permit(self):
        """重投（重复调试）不多发许可，沿用原回执。"""
        entry1, _ = self.svc.run_action(self.device["id"], "调试设备")
        self.assertIsNotNone(entry1)
        entry2, message2 = self.svc.run_action(self.device["id"], "调试设备")
        self.assertIsNotNone(entry2)
        self.assertIn("未重复签发", message2)
        receipt = sound_test.sound_test_receipt(self.device["id"])
        self.assertEqual(receipt["permit_count"], 1, "重投后许可数量不应增加")
        self.assertEqual(entry2["调试试音"], f"许可{receipt['permits'][0]['permit_no']}")

    def test_issue_endpoint_idempotent(self):
        """直接调用签发入口两次，第二次不重复签发。"""
        first = sound_test.issue_sound_test_permit(self.device["id"])
        self.assertTrue(first["ok"])
        self.assertTrue(first["issued"])
        second = sound_test.issue_sound_test_permit(self.device["id"])
        self.assertTrue(second["ok"])
        self.assertFalse(second["issued"], "第二次应为沿用而非新签发")
        self.assertEqual(first["permit"]["permit_no"], second["permit"]["permit_no"])
        self.assertEqual(len(sound_test.permits_for_device(self.device["id"])), 1)

    def test_receipt_reopen_shows_same_permit(self):
        """提交后重新打开受理回执，回执内容一致。"""
        sound_test.issue_sound_test_permit(self.device["id"])
        receipt1 = sound_test.sound_test_receipt(self.device["id"])
        sound_test.issue_sound_test_permit(self.device["id"])
        receipt2 = sound_test.sound_test_receipt(self.device["id"])
        self.assertEqual(receipt1["permit_count"], receipt2["permit_count"])
        self.assertEqual(
            [p["permit_no"] for p in receipt1["permits"]],
            [p["permit_no"] for p in receipt2["permits"]],
        )


class TestOwnershipConflict(unittest.TestCase):
    """归属更正冲突：A01 设备被同时填了 A01 和 B01，更正尚待核实。

    种子数据：设备3（BOOT-A01 无线话筒）已持有专用回路试音许可
    STAV-0003-1（覆盖回路 ELEC-A01-2），尚未试音。
    """

    DEVICE_ID = 3
    CONFLICT_REMARK = "BOOT-A01 BOOT-B01 归属更正待核实"

    def setUp(self):
        self.svc = service_for("audio_visual")
        self.device = store.find("audio_visual", self.DEVICE_ID)
        self.original_state = dict(self.device)

    def tearDown(self):
        self.device.clear()
        self.device.update(self.original_state)

    def _make_conflict(self):
        self.device["备注说明"] = self.CONFLICT_REMARK

    def test_seed_permit_exists_not_yet_used(self):
        """种子许可 STAV-0003-1 覆盖专用回路 ELEC-A01-2。"""
        permit = sound_test.active_permit(self.DEVICE_ID)
        self.assertIsNotNone(permit)
        self.assertEqual(permit["permit_no"], "STAV-0003-1")
        self.assertEqual(permit["booth_no"], "BOOT-A01")
        self.assertEqual(permit["circuits"], ["ELEC-A01-2"])
        self.assertEqual(self.device["调试试音"], "待试音")

    def test_clear_state_allows_reuse(self):
        """归属未更正前：核验允许试音，沿用原许可。"""
        evaluation = sound_test.evaluate_sound_test(self.DEVICE_ID)
        self.assertTrue(evaluation["ok"])
        self.assertEqual(evaluation["decision"], "reuse")

    def test_conflict_blocks_new_request(self):
        """归属冲突时新请求被拒，并指明错位展位与历史许可覆盖回路。"""
        self._make_conflict()
        evaluation = sound_test.evaluate_sound_test(self.DEVICE_ID)
        self.assertFalse(evaluation["ok"], "归属冲突时不应允许新调试许可")
        self.assertEqual(evaluation["decision"], "reject")
        self.assertEqual(evaluation["ownership"]["status"], "conflict")
        self.assertEqual(evaluation["ownership"]["misplaced_booths"], ["BOOT-B01"])
        reason = evaluation["reason"]
        self.assertIn("BOOT-A01", reason)
        self.assertIn("BOOT-B01", reason)
        self.assertIn("STAV-0003-1", reason)
        self.assertIn("ELEC-A01-2", reason)

    def test_new_request_via_action_rejected(self):
        """另一班提交新请求（未出示原许可）：拒绝且不多发许可。"""
        self._make_conflict()
        entry, message = self.svc.run_action(self.DEVICE_ID, "调试设备")
        self.assertIsNone(entry)
        self.assertIn("归属冲突", message)
        self.assertEqual(len(sound_test.permits_for_device(self.DEVICE_ID)), 1)

    def test_original_permit_holder_can_continue(self):
        """班组凭已发的原许可继续办理：允许试音，不重发许可。"""
        self._make_conflict()
        evaluation = sound_test.evaluate_sound_test(
            self.DEVICE_ID, presented_permit="STAV-0003-1")
        self.assertTrue(evaluation["ok"])
        self.assertEqual(evaluation["decision"], "reuse")
        entry, message = self.svc.run_action(
            self.DEVICE_ID, "调试设备", remark="凭原许可STAV-0003-1继续办理")
        self.assertIsNotNone(entry, f"凭原许可应可继续办理: {message}")
        self.assertIn("STAV-0003-1", message)
        self.assertEqual(len(sound_test.permits_for_device(self.DEVICE_ID)), 1,
                         "继续办理不应产生新许可")

    def test_historical_permit_retains_circuit(self):
        """归属被改动后，历史已办回执仍保留所用回路 ELEC-A01-2。"""
        self._make_conflict()
        receipt = sound_test.sound_test_receipt(self.DEVICE_ID)
        self.assertEqual(receipt["permit_count"], 1)
        historical = receipt["permits"][0]
        self.assertEqual(historical["circuits"], ["ELEC-A01-2"])
        self.assertEqual(historical["booth_no"], "BOOT-A01")
        # 回路未被改动，许可仍然有效
        self.assertTrue(receipt["evaluation"]["permit_valid"])

    def test_wrong_presented_permit_rejected(self):
        """出示不存在的许可号不能绕过归属冲突。"""
        self._make_conflict()
        evaluation = sound_test.evaluate_sound_test(
            self.DEVICE_ID, presented_permit="STAV-9999-9")
        self.assertFalse(evaluation["ok"])


class TestOwnershipUnclear(unittest.TestCase):
    """归属不明时不能发新调试许可。"""

    def test_no_booth_ref_rejected(self):
        device = register_device("", model="无归属音箱")
        evaluation = sound_test.evaluate_sound_test(device["id"])
        self.assertFalse(evaluation["ok"])
        self.assertIn("归属不明", evaluation["reason"])

    def test_unknown_booth_rejected(self):
        ownership = sound_test.resolve_ownership({"备注说明": "展位BOOT-Z99需复查"})
        self.assertEqual(ownership["status"], "unclear")
        self.assertEqual(ownership["unknown_booths"], ["BOOT-Z99"])

    def test_register_unknown_booth_blocked(self):
        """登记时引用未登记展位应被校验拦下（含嵌文字写法）。"""
        svc = service_for("audio_visual")
        errors = svc.validate_entry({
            "设备型号": "测试", "安装位置": "测试", "信号线路": "测试",
            "备注说明": "展位BOOT-Z99需复查供电",
        })
        self.assertTrue(any("BOOT-Z99" in e for e in errors))


class TestCircuitTrace(unittest.TestCase):
    """用电配置工作台：回路 → 试音许可追溯。"""

    def test_trace_dedicated_circuit(self):
        """ELEC-A01-2（设备回路）支撑种子许可 STAV-0003-1。"""
        trace = sound_test.circuit_sound_test_trace(2)
        self.assertTrue(trace["ok"])
        self.assertEqual(trace["circuit_no"], "ELEC-A01-2")
        self.assertEqual(trace["booth_no"], "BOOT-A01")
        self.assertTrue(trace["verified"])
        permit_nos = [p["permit_no"] for p in trace["permits"]]
        self.assertIn("STAV-0003-1", permit_nos)

    def test_trace_lighting_circuit_has_no_permit(self):
        """ELEC-A01-1（照明回路）不支撑任何试音许可。"""
        trace = sound_test.circuit_sound_test_trace(1)
        self.assertTrue(trace["ok"])
        self.assertEqual(trace["permit_count"], 0)

    def test_trace_missing_circuit(self):
        trace = sound_test.circuit_sound_test_trace(999)
        self.assertFalse(trace["ok"])


class TestUpdateEntry(unittest.TestCase):
    """更正登记：现场人员提交设备归属更正。"""

    def test_update_remark_records_event(self):
        device = register_device("BOOT-A01 更正前")
        svc = service_for("audio_visual")
        entry, errors = svc.update_entry(device["id"], {"备注说明": "BOOT-A01 更正后"})
        self.assertEqual(errors, [])
        self.assertEqual(entry["备注说明"], "BOOT-A01 更正后")
        events = [
            e for e in store.event_log.for_module("audio_visual", device["id"])
            if e["action"] == "更正登记"
        ]
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["before"]["备注说明"], "BOOT-A01 更正前")

    def test_update_validates_booth_exists(self):
        device = register_device("BOOT-A01 待更正")
        svc = service_for("audio_visual")
        entry, errors = svc.update_entry(device["id"], {"备注说明": "BOOT-Z99"})
        self.assertIsNone(entry)
        self.assertTrue(any("BOOT-Z99" in e for e in errors))
        self.assertEqual(device["备注说明"], "BOOT-A01 待更正")

    def test_update_keeps_required_fields(self):
        device = register_device("BOOT-A01 必填校验")
        svc = service_for("audio_visual")
        entry, errors = svc.update_entry(device["id"], {"设备型号": ""})
        self.assertIsNone(entry)
        self.assertTrue(any("设备型号" in e for e in errors))


if __name__ == "__main__":
    unittest.main(verbosity=2)
