"""影音布置领域服务：设备安装位置合规检查、信号线路连通性校验、展位关联。

调试试音统一走 sound_test 许可引擎：按设备归属与回路核验关联出具
可追溯的试音回执；归属不明时不发新调试许可；历史回执保留所用回路。
"""
from __future__ import annotations

import copy
from typing import Any

from app.services import sound_test
from app.services.base import BaseModuleService
from app.store import store


class AudioVisualService(BaseModuleService):
    MODULE = "audio_visual"
    ENTITY = "影音设备"
    OPERATION_TERM = "调试设备"
    LIST_FIELDS = ["设备型号", "安装位置", "信号线路", "调试试音", "登记编号", "负责人", "生效版本", "备注说明"]
    REQUIRED_FIELDS = ["设备型号", "安装位置", "信号线路"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"调试设备": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = []
    RELATED_MODULES = ["electrical", "booth"]

    def validate_entry(self, values: dict[str, Any]) -> list[str]:
        errors: list[str] = []
        model = str(values.get("设备型号", "")).strip()
        if not model:
            errors.append("设备型号不能为空")
        # 跨模块校验：备注说明中引用的每个展位都必须已登记
        # （展位号可能嵌在文字里，如"展位BOOT-B01需复查供电"，用正则提取）
        remark = str(values.get("备注说明", "")).strip()
        for booth_no in sound_test.extract_booth_refs(remark):
            if store.find_booth(booth_no) is None:
                errors.append(f"展位 {booth_no} 不存在，请先登记展位")
        return errors

    def validate_action(self, entry_id: int, action: str) -> tuple[bool, str]:
        if action == "调试设备":
            evaluation = sound_test.evaluate_sound_test(entry_id)
            return evaluation["ok"], evaluation["reason"]
        return True, ""

    def run_action(
        self, entry_id: int, action: str, remark: str | None = None
    ) -> tuple[dict[str, Any] | None, str]:
        if action != "调试设备":
            return super().run_action(entry_id, action, remark=remark)

        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"

        # 办理时如出示原许可号（如"凭原许可STAV-0003-1继续办理"），按原许可核验
        presented = sound_test.permit_no_from_text(remark)
        evaluation = sound_test.evaluate_sound_test(entry_id, presented_permit=presented)
        if not evaluation["ok"]:
            return None, evaluation["reason"]

        # 签发/沿用试音许可：幂等，重投不会多发许可
        issuance = sound_test.issue_sound_test_permit(entry_id, evaluation=evaluation)
        if not issuance["ok"]:
            return None, issuance["message"]
        permit = issuance["permit"]

        target = self.ACTION_RULES[action]
        before_state = copy.deepcopy(entry)
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        entry["调试试音"] = f"许可{permit['permit_no']}"

        store.event_log.record(
            module=self.MODULE,
            entry_id=entry_id,
            action=action,
            before=before_state,
            after=copy.deepcopy(entry),
            extra={
                "permit_no": permit["permit_no"],
                "booth_no": permit["booth_no"],
                "circuits": list(permit["circuits"]),
                "permit_reused": not issuance["issued"],
            },
        )
        store.rebuild_indices()

        circuits_text = "、".join(permit["circuits"])
        if issuance["issued"]:
            message = (
                f"{self.ENTITY}已{action}：签发试音许可 {permit['permit_no']}，"
                f"展位 {permit['booth_no']}，授权回路 {circuits_text}"
            )
        else:
            message = (
                f"{self.ENTITY}已{action}：沿用有效试音许可 {permit['permit_no']}"
                f"（展位 {permit['booth_no']}，回路 {circuits_text}），未重复签发"
            )
        return entry, message

    def domain_snapshot(self) -> dict[str, Any]:
        base = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        booth_linked = sum(1 for r in rows if "BOOT-" in str(r.get("备注说明", "")))
        base["booth_linked_count"] = booth_linked
        base["sound_test_permit_count"] = sum(
            len(sound_test.permits_for_device(int(r.get("id", 0)))) for r in rows
        )
        return base
