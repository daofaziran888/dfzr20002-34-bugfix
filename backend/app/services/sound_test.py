"""影音试音许可引擎：设备归属解析、回路核验关联、可追溯回执与幂等发放。

修复背景：影音设备备注里的展位编号可能嵌在文字中（如"展位BOOT-B01需复查供电"），
旧实现按空格分词再 startswith("BOOT-") 匹配，漏掉嵌入文本的展位号，
导致调试设备时跳过用电回路核验，错误地允许试音。

规则：
- 只有归属清晰的设备才能签发新试音许可；归属不明或归属冲突（更正待核实）时
  不能签发新许可。
- 只有本展位已核验（已确认）的用电回路可授权试音；许可优先关联标记为
  设备/专用的回路。
- 试音许可写入事件日志，历史已办回执永久保留其所用回路。
- 重投（重复申请）不重复签发：已有有效许可时直接沿用原回执。
"""
from __future__ import annotations

import copy
import re
from typing import Any

from app.store import store

# 展位编号可能出现在备注任意位置，用正则提取而不是按空格分词。
BOOT_REF_PATTERN = re.compile(r"BOOT-[A-Za-z0-9]+", re.IGNORECASE)
PERMIT_NO_PATTERN = re.compile(r"STAV-\d+-\d+", re.IGNORECASE)

PERMIT_ACTION = "签发试音许可"
PERMIT_PREFIX = "STAV"

# 影音设备优先取电的回路备注关键词（专用/设备回路）。
DEDICATED_HINTS = ("设备", "专用", "影音", "音响")


def extract_booth_refs(text: Any) -> list[str]:
    """从任意文本中提取全部展位编号（去重、保持出现顺序、统一大写）。"""
    refs: list[str] = []
    for match in BOOT_REF_PATTERN.finditer(str(text or "")):
        ref = match.group(0).upper()
        if ref not in refs:
            refs.append(ref)
    return refs


def permit_no_from_text(text: Any) -> str | None:
    """从办理备注中提取试音许可号（如"凭原许可STAV-0003-1继续办理"）。"""
    match = PERMIT_NO_PATTERN.search(str(text or ""))
    return match.group(0).upper() if match else None


def resolve_ownership(entry: dict[str, Any]) -> dict[str, Any]:
    """解析影音设备的展位归属。

    status:
      "clear"   —— 备注唯一指向一个已登记展位
      "unclear" —— 没有展位引用，或引用的展位未登记
      "conflict"—— 同时引用多个展位（归属更正尚待核实）
    """
    remark = str(entry.get("备注说明", ""))
    refs = extract_booth_refs(remark)
    known = [ref for ref in refs if store.find_booth(ref) is not None]
    unknown = [ref for ref in refs if store.find_booth(ref) is None]

    if len(refs) >= 2:
        status = "conflict"
        booth_no = None
    elif len(known) == 1:
        status = "clear"
        booth_no = known[0]
    else:
        status = "unclear"
        booth_no = None

    return {
        "status": status,
        "booth_no": booth_no,
        "booths": refs,
        "known_booths": known,
        "unknown_booths": unknown,
        "misplaced_booths": [],
        "remark": remark,
    }


def verified_circuits(booth_no: str) -> list[dict[str, Any]]:
    """本展位已核验（已确认）的用电回路。"""
    return [
        circuit for circuit in store.booth_electrical(booth_no)
        if circuit.get("status") == "已确认"
    ]


def dedicated_circuits(booth_no: str) -> list[dict[str, Any]]:
    """授权试音的回路：本展位已核验回路中标记为设备/专用的专用回路；
    没有专用标记时退回全部已核验回路。"""
    verified = verified_circuits(booth_no)
    dedicated = [
        circuit for circuit in verified
        if any(hint in str(circuit.get("备注说明", "")) for hint in DEDICATED_HINTS)
    ]
    return dedicated or verified


def _permit_from_event(event: dict[str, Any]) -> dict[str, Any]:
    extra = event.get("extra", {})
    return {
        "permit_no": extra.get("permit_no", ""),
        "booth_no": extra.get("booth_no", ""),
        "circuits": list(extra.get("circuits", [])),
        "device_entry_id": event.get("entry_id"),
        "device_model": extra.get("device_model", ""),
        "issued_event_id": event.get("id"),
        "issued_at": event.get("timestamp"),
    }


def permits_for_device(entry_id: int) -> list[dict[str, Any]]:
    """该设备的全部试音许可（按签发时间升序）。历史回执保留所用回路。"""
    permits: list[dict[str, Any]] = []
    for event in store.event_log.for_module("audio_visual", entry_id):
        if event.get("action") == PERMIT_ACTION:
            permits.append(_permit_from_event(event))
    return permits


def active_permit(entry_id: int) -> dict[str, Any] | None:
    """设备最新一张试音许可；没有则为 None。"""
    permits = permits_for_device(entry_id)
    return permits[-1] if permits else None


def permits_for_circuit(circuit_no: str) -> list[dict[str, Any]]:
    """覆盖指定回路编号的全部试音许可（用电配置工作台的追溯视角）。"""
    results: list[dict[str, Any]] = []
    for event in store.event_log.for_module("audio_visual"):
        if event.get("action") != PERMIT_ACTION:
            continue
        permit = _permit_from_event(event)
        if circuit_no in permit["circuits"]:
            results.append(permit)
    return results


def _permit_circuit_status(permit: dict[str, Any]) -> list[dict[str, Any]]:
    """历史许可覆盖的回路当前是否仍是本展位已核验回路。"""
    still_verified = {c.get("回路编号") for c in verified_circuits(permit["booth_no"])}
    return [
        {"回路编号": circuit_no, "仍有效": circuit_no in still_verified}
        for circuit_no in permit["circuits"]
    ]


def evaluate_sound_test(entry_id: int, presented_permit: str | None = None) -> dict[str, Any]:
    """核验设备当前是否允许试音、能否签发新许可。

    decision:
      "issue" —— 归属清晰且本展位有已核验回路，可签发新许可
      "reuse" —— 已有有效许可，沿用原回执（重投不再签发）
      "reject"—— 归属不明/冲突或回路未核验，不能签发新许可
    """
    entry = store.find("audio_visual", entry_id)
    if entry is None:
        return {
            "ok": False,
            "decision": "reject",
            "reason": f"影音设备 {entry_id} 不存在或已归档",
            "entry_id": entry_id,
            "device_model": "",
            "ownership": {"status": "unclear", "booth_no": None, "booths": [],
                          "known_booths": [], "unknown_booths": [],
                          "misplaced_booths": [], "remark": ""},
            "authorized_circuits": [],
            "active_permit": None,
            "permit_valid": False,
            "permit_circuits": [],
            "presented_permit": presented_permit,
        }

    ownership = resolve_ownership(entry)
    permit = active_permit(entry_id)
    permit_circuits: list[dict[str, Any]] = []
    permit_valid = False
    if permit:
        permit_circuits = _permit_circuit_status(permit)
        permit_valid = bool(permit["circuits"]) and all(
            item["仍有效"] for item in permit_circuits
        )
    # 有错位的展位归属：与历史许可归属不一致的引用展位
    if permit:
        ownership["misplaced_booths"] = [
            booth for booth in ownership["booths"] if booth != permit["booth_no"]
        ]

    result: dict[str, Any] = {
        "ok": False,
        "decision": "reject",
        "reason": "",
        "entry_id": entry_id,
        "device_model": entry.get("设备型号", ""),
        "ownership": ownership,
        "authorized_circuits": [],
        "active_permit": permit,
        "permit_valid": permit_valid,
        "permit_circuits": permit_circuits,
        "presented_permit": presented_permit,
    }

    if ownership["status"] == "clear":
        booth_no = ownership["booth_no"]
        circuits = dedicated_circuits(booth_no)
        circuit_nos = [str(c.get("回路编号", "")) for c in circuits]
        if not circuits:
            result["reason"] = f"展位 {booth_no} 没有已核验的用电回路，不能授权试音"
            return result
        result["authorized_circuits"] = [
            {
                "id": c.get("id"),
                "回路编号": c.get("回路编号", ""),
                "额定功率": c.get("额定功率", ""),
                "status": c.get("status", ""),
            }
            for c in circuits
        ]
        if permit and permit_valid and permit["booth_no"] == booth_no:
            result["ok"] = True
            result["decision"] = "reuse"
            result["reason"] = (
                f"设备已持有有效试音许可 {permit['permit_no']}"
                f"（展位 {booth_no}，回路 {'、'.join(permit['circuits'])}），重投不再签发新许可"
            )
            return result
        result["ok"] = True
        result["decision"] = "issue"
        result["reason"] = (
            f"设备归属 {booth_no}，已核验回路 {'、'.join(circuit_nos)} 可授权试音"
        )
        return result

    if ownership["status"] == "conflict":
        conflict_text = "、".join(ownership["booths"])
        misplaced_text = ""
        if ownership["misplaced_booths"]:
            misplaced_text = f"；错位归属：{'、'.join(ownership['misplaced_booths'])}"
        if permit and permit_valid:
            historical = (
                f"历史许可 {permit['permit_no']} 归属 {permit['booth_no']}，"
                f"覆盖回路 {'、'.join(permit['circuits'])}"
            )
            if presented_permit and presented_permit == permit["permit_no"]:
                result["ok"] = True
                result["decision"] = "reuse"
                result["reason"] = (
                    f"凭原许可继续办理：{historical}，回路仍为本展位已核验回路，允许试音；"
                    f"注意设备归属更正尚待核实{misplaced_text}"
                )
                return result
            result["reason"] = (
                f"设备归属冲突（{conflict_text}），更正尚待核实，归属不明时不能签发新调试许可；"
                f"{historical}{misplaced_text}"
            )
            return result
        result["reason"] = (
            f"设备归属冲突（{conflict_text}），更正尚待核实，归属不明时不能签发新调试许可"
        )
        return result

    # 归属不明
    if ownership["unknown_booths"]:
        result["reason"] = (
            f"展位 {'、'.join(ownership['unknown_booths'])} 未登记，"
            "设备归属不明，不能签发新调试许可"
        )
    else:
        result["reason"] = "设备备注未标明展位归属，归属不明时不能签发新调试许可"
    return result


def issue_sound_test_permit(
    entry_id: int, evaluation: dict[str, Any] | None = None
) -> dict[str, Any]:
    """签发试音许可（幂等）。

    归属清晰且本展位有已核验回路时才签发；已有有效许可时直接沿用，
    重复提交不会产生新许可。许可写入事件日志，回执可追溯。
    """
    evaluation = evaluation or evaluate_sound_test(entry_id)
    if evaluation["decision"] == "reuse":
        return {
            "ok": True,
            "issued": False,
            "permit": evaluation["active_permit"],
            "evaluation": evaluation,
            "message": "已持有有效试音许可，未重复签发",
        }
    if evaluation["decision"] != "issue":
        return {
            "ok": False,
            "issued": False,
            "permit": evaluation["active_permit"],
            "evaluation": evaluation,
            "message": evaluation["reason"],
        }

    entry = store.find("audio_visual", entry_id)
    booth_no = evaluation["ownership"]["booth_no"]
    circuits = [item["回路编号"] for item in evaluation["authorized_circuits"]]
    sequence = len(permits_for_device(entry_id)) + 1
    permit_no = f"{PERMIT_PREFIX}-{entry_id:04d}-{sequence}"
    event = store.event_log.record(
        module="audio_visual",
        entry_id=entry_id,
        action=PERMIT_ACTION,
        after=copy.deepcopy(entry),
        extra={
            "permit_no": permit_no,
            "booth_no": booth_no,
            "circuits": circuits,
            "device_model": entry.get("设备型号", "") if entry else "",
        },
    )
    permit = _permit_from_event(event)
    return {
        "ok": True,
        "issued": True,
        "permit": permit,
        "evaluation": evaluation,
        "message": (
            f"已签发试音许可 {permit_no}，展位 {booth_no}，"
            f"授权回路 {'、'.join(circuits)}"
        ),
    }


def sound_test_receipt(entry_id: int) -> dict[str, Any]:
    """受理回执：重新打开可核对当前核验结论与历史许可实际覆盖的回路。"""
    entry = store.find("audio_visual", entry_id)
    evaluation = evaluate_sound_test(entry_id)
    permits = permits_for_device(entry_id)
    return {
        "ok": evaluation["ok"],
        "entry_id": entry_id,
        "device": copy.deepcopy(entry) if entry else None,
        "evaluation": evaluation,
        "permits": permits,
        "permit_count": len(permits),
        "message": evaluation["reason"],
    }


def circuit_sound_test_trace(circuit_id: int) -> dict[str, Any]:
    """用电配置工作台视角：回路核验状态与其支撑的试音许可回执。"""
    circuit = store.find("electrical", circuit_id)
    if circuit is None:
        return {"ok": False, "reason": f"用电回路 {circuit_id} 不存在或已归档"}
    circuit_no = str(circuit.get("回路编号", ""))
    booth_no = str(circuit.get("所属展位", ""))
    permits = permits_for_circuit(circuit_no)
    devices: list[dict[str, Any]] = []
    for permit in permits:
        device = store.find("audio_visual", int(permit["device_entry_id"]))
        devices.append({
            "permit": permit,
            "device": copy.deepcopy(device) if device else None,
            "device_current_booths": extract_booth_refs(
                device.get("备注说明", "") if device else ""
            ),
        })
    return {
        "ok": True,
        "circuit": copy.deepcopy(circuit),
        "circuit_no": circuit_no,
        "booth_no": booth_no,
        "verified": circuit.get("status") == "已确认",
        "permits": permits,
        "devices": devices,
        "permit_count": len(permits),
    }
