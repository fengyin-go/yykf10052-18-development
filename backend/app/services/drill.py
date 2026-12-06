"""恢复演练域：演练报告导入、材料更正、设备验收与设备待办。

业务约定
--------
* 演练报告按内容归档：同一演练、同一项目材料只留一条演练依据。
  文件名或重复上传不产生第二条依据。
* 报告绑定首次接收时的模拟设备，且该设备必须已经同意。
  把 M5 的报告原样传到 M6 只会命中已有依据，不会给 M6 增加验收资格。
* 每个项目（恢复读槽 / 恢复用时）按材料版本独立流转。更正只影响被更正
  的项目，已独立批准的读槽项目不会被连带改写。
* 设备验收受理时冻结当时采用的同轮材料；后续更正只把对应项目推入
  复测待办，已冻结的结论和用时仍按受理时那轮材料展示。
* 校验清单时必须同时匹配设备、报告编号和材料版本，拒绝拿另一台设备
  或另一版本的用时记过关。
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
from typing import Any

from app.store import store

REPORT_MODULE = "drill_report"
ACCEPTANCE_MODULE = "drill_acceptance"
TODO_MODULE = "device_todo"
DEVICE_MODULE = "sim_device"
HSM_MODULE = "hsm"

SLOT = "恢复读槽"
TIME = "恢复用时"
PROJECTS = [SLOT, TIME]

PASS = "通过"
RETEST = "待复测"
FAIL = "未通过"

PROJECT_ALIASES = {
    "恢复读槽": SLOT, "读槽": SLOT, "读槽记录": SLOT, "槽位恢复": SLOT,
    "slot": SLOT, "slot_read": SLOT, "read_slot": SLOT,
    "恢复用时": TIME, "用时": TIME, "用时验收": TIME, "恢复时长": TIME,
    "duration": TIME, "time": TIME,
}

CONCLUSION_ALIASES = {
    "通过": PASS, "合格": PASS, "pass": PASS, "ok": PASS, "okay": PASS,
    "待复测": RETEST, "复测": RETEST, "需复测": RETEST, "retest": RETEST,
    "pending": RETEST,
    "未通过": FAIL, "不通过": FAIL, "不合格": FAIL, "fail": FAIL,
    "failed": FAIL, "ng": FAIL,
}

CONCLUSION_KEYS = ("结论", "conclusion", "结果", "result", "status", "验收结论")
PROJECT_KEYS = ("项目", "project", "name", "项目名称")
DURATION_KEYS = ("用时秒", "用时", "duration", "duration_seconds", "秒数", "耗时")
VERSION_KEYS = ("版本", "version", "material_version", "材料版本")
NOTE_KEYS = ("备注", "note", "说明", "remark")
OPERATOR_KEYS = ("经办人", "operator", "检测员", "负责人")


class DrillError(Exception):
    """可直接回给操作员的业务拒绝。"""


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _join(values: list[str]) -> str:
    return "、".join(values)


def _digest(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def normalize_project(value: Any) -> str | None:
    """把“读槽 / slot_read”等别名归一到验收清单里的项目名。"""
    raw = _text(value)
    if not raw:
        return None
    key = raw.casefold()
    for alias, project in PROJECT_ALIASES.items():
        if alias.casefold() == key:
            return project
    for alias, project in PROJECT_ALIASES.items():
        if alias.casefold() in key:
            return project
    return None


def normalize_conclusion(value: Any) -> str | None:
    raw = _text(value)
    if not raw:
        return None
    key = raw.casefold()
    if key in CONCLUSION_ALIASES:
        return CONCLUSION_ALIASES[key]
    for alias, conclusion in CONCLUSION_ALIASES.items():
        if alias.casefold() in key:
            return conclusion
    return None


def parse_duration(value: Any) -> int | float | None:
    """把 12、“12秒”、“00:00:12”、“12s” 统一成秒数。"""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return value
    raw = _text(value)
    if not raw:
        return None
    clock = re.search(r"\d{1,2}:\d{2}:\d{2}", raw)
    if clock:
        hour, minute, second = (int(part) for part in clock.group(0).split(":"))
        return hour * 3600 + minute * 60 + second
    match = re.search(r"(\d+(?:\.\d+)?)\s*(?:秒|s|sec|seconds?)?", raw, re.I)
    if not match:
        return None
    number = float(match.group(1))
    return int(number) if number.is_integer() else number


def _split_line(line: str) -> tuple[str, str] | None:
    for separator in (":", "：", "="):
        if separator in line:
            key, value = line.split(separator, 1)
            return key.strip(), value.strip()
    return None


def _project_from_text(value: str) -> tuple[str, int | float | None]:
    conclusion = normalize_conclusion(value)
    duration = parse_duration(value)
    if conclusion is None:
        if "复测" in value:
            conclusion = RETEST
        elif duration is not None:
            conclusion = PASS
    return conclusion or RETEST, duration


def _normalize_item(project_value: Any, payload: Any) -> dict[str, Any]:
    project = normalize_project(project_value)
    if project is None:
        project = normalize_project(payload) if isinstance(payload, str) else None
    if project is None:
        raise DrillError(f"无法识别演练项目「{_text(project_value)}」，仅支持恢复读槽、恢复用时")

    if isinstance(payload, str):
        conclusion, duration = _project_from_text(payload)
        return {"project": project, "conclusion": conclusion,
                "duration_seconds": duration, "operator": "", "note": "", "version": None}

    if not isinstance(payload, dict):
        raise DrillError(f"项目「{project}」的材料格式无法识别")

    if normalize_project(payload.get("project") or payload.get("项目")) not in (None, project):
        project = normalize_project(payload.get("project") or payload.get("项目")) or project

    conclusion = None
    for key in CONCLUSION_KEYS:
        if key in payload:
            conclusion = normalize_conclusion(payload[key])
            if conclusion:
                break
    duration = None
    for key in DURATION_KEYS:
        if key in payload:
            duration = parse_duration(payload[key])
            if duration is not None:
                break
    if conclusion is None:
        if _text(payload.get("retest")) not in ("", "False", "false", "0"):
            conclusion = RETEST
        elif duration is not None:
            conclusion = PASS
    if conclusion is None:
        raise DrillError(f"项目「{project}」缺少可识别的结论（通过 / 待复测 / 未通过）")
    version = None
    for key in VERSION_KEYS:
        if key in payload and _text(payload[key]):
            version = _as_version(payload[key])
            break
    operator = next((_text(payload[key]) for key in OPERATOR_KEYS if key in payload), "")
    note = next((_text(payload[key]) for key in NOTE_KEYS if key in payload), "")
    return {"project": project, "conclusion": conclusion, "duration_seconds": duration,
            "operator": operator, "note": note, "version": version}


def _as_version(value: Any) -> int | None:
    raw = _text(value)
    match = re.search(r"\d+", raw)
    return int(match.group(0)) if match else None


def _payload_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """从声明的 items / checklist / 键值对中取出项目材料。"""
    raw = payload.get("items")
    if raw is None:
        raw = payload.get("checklist")
    if raw is None:
        raw = payload.get("materials")
    if raw is None:
        raw = payload.get("projects")
    if raw is not None:
        if isinstance(raw, dict):
            entries = [(key, value) for key, value in raw.items()]
        elif isinstance(raw, list):
            entries = []
            for entry in raw:
                if isinstance(entry, dict):
                    project = next((entry[key] for key in PROJECT_KEYS if key in entry), None)
                    entries.append((project, entry))
                else:
                    entries.append((entry, entry))
        else:
            raise DrillError("演练报告的项目材料应为对象或数组")
        items = []
        for project, value in entries:
            if isinstance(value, dict):
                merged = dict(value)
                merged.setdefault("project", project)
                items.append(_normalize_item(project, merged))
            else:
                items.append(_normalize_item(project, value))
        return items
    # 兼容直接把项目名放在顶层字段的报告。
    items = []
    for key, value in payload.items():
        project = normalize_project(key)
        if project and project not in {item["project"] for item in items}:
            items.append(_normalize_item(project, value))
    return items


def parse_report_content(content: str) -> dict[str, Any]:
    """解析上传的报告文件，支持 JSON 与“键: 值”文本。"""
    raw = _text(content)
    if not raw:
        raise DrillError("报告内容为空")
    parsed: dict[str, Any] = {}
    try:
        loaded = json.loads(raw)
    except json.JSONDecodeError:
        loaded = None
    if isinstance(loaded, dict):
        parsed = loaded
    else:
        metadata: dict[str, str] = {}
        items: dict[str, str] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            pair = _split_line(line)
            if not pair:
                continue
            key, value = pair
            if normalize_project(key):
                items[key] = value
            else:
                metadata[key.casefold()] = value
        parsed = dict(metadata)
        if items:
            parsed["materials"] = items
    if "演练编号" in parsed and "drill_id" not in parsed:
        parsed["drill_id"] = parsed["演练编号"]
    if "设备编号" in parsed and "device_id" not in parsed:
        parsed["device_id"] = parsed["设备编号"]
    if "报告名称" in parsed and "file_name" not in parsed:
        parsed["file_name"] = parsed["报告名称"]
    return parsed


def _device_consent(device_id: str) -> tuple[bool, list[str], str]:
    """模拟设备的同意状态与验收清单。

    只认已登记的模拟设备；加密机状态里的设备只有显式写了“已同意”才算同意，
    不会因为运行状态正常就默认取得验收资格。
    """
    for row in store.rows(DEVICE_MODULE):
        if _text(row.get("设备编号")) == device_id:
            consent = _text(row.get("同意状态") or row.get("状态"))
            checklist = row.get("验收清单") or list(PROJECTS)
            return consent == "已同意", [normalize_project(item) or item for item in checklist], "sim_device"
    for row in store.rows(HSM_MODULE):
        if _text(row.get("设备编号")) == device_id:
            consent = _text(row.get("同意状态"))
            checklist = row.get("验收清单") or list(PROJECTS)
            return consent == "已同意", [normalize_project(item) or item for item in checklist], "hsm"
    return False, [], "missing"


def _material(report: dict[str, Any], project: str) -> dict[str, Any] | None:
    return (report.get("materials") or {}).get(project)


def _version(material: dict[str, Any], version: int | None) -> tuple[dict[str, Any] | None, int]:
    current = int(material.get("current_version") or 0)
    if version is None:
        version = current
    for record in material.get("versions", []):
        if int(record.get("version", 0)) == version:
            return record, version
    return None, version


def _version_fingerprint(project: str, version: dict[str, Any]) -> str:
    return _digest({
        "project": project,
        "conclusion": version.get("conclusion"),
        "duration_seconds": version.get("duration_seconds"),
    })


def _bump_material(report: dict[str, Any], project: str, conclusion: str,
                   duration: int | float | None, source: str, operator: str, note: str) -> dict[str, Any]:
    material = _material(report, project)
    if material is None:
        raise DrillError(f"演练报告没有项目「{project}」的材料")
    version_no = int(material.get("current_version") or 0) + 1
    record = {
        "version": version_no,
        "conclusion": conclusion,
        "duration_seconds": duration,
        "source": source,
        "operator": operator,
        "note": note,
        "at": _now(),
    }
    record["fingerprint"] = _version_fingerprint(project, record)
    material.setdefault("versions", []).append(record)
    material["current_version"] = version_no
    material["status"] = conclusion
    material["updated_at"] = record["at"]
    return record


def _report_fingerprint(report: dict[str, Any]) -> str:
    """同一演练、同一设备、同一轮项目材料 → 同一 fingerprint。"""
    materials = {
        project: {
            "version": material.get("current_version"),
            "fingerprint": (material.get("versions") or [{}])[-1].get("fingerprint"),
        }
        for project, material in (report.get("materials") or {}).items()
    }
    return _digest({"drill_id": report.get("演练编号"), "device_id": report.get("设备编号"),
                    "materials": materials})


def _refresh_fingerprint(report: dict[str, Any]) -> None:
    report["fingerprint"] = _report_fingerprint(report)


def _build_report(payload: dict[str, Any], file_name: str, content: str) -> dict[str, Any]:
    items = _payload_items(payload)
    if not items:
        raise DrillError("演练报告未包含恢复读槽或恢复用时项目")
    drill_id = _text(payload.get("演练编号") or payload.get("drill_id"))
    device_id = _text(payload.get("设备编号") or payload.get("device_id"))
    if not drill_id:
        raise DrillError("演练报告缺少演练编号")
    if not device_id:
        raise DrillError("演练报告缺少设备编号，无法绑定模拟设备")
    name = _text(file_name or payload.get("file_name") or payload.get("报告名称")) or f"{drill_id}.report"
    materials: dict[str, Any] = {}
    for item in items:
        project = item["project"]
        if project in materials:
            raise DrillError(f"演练报告重复声明项目「{project}」")
        version = {
            "version": 1,
            "conclusion": item["conclusion"],
            "duration_seconds": item["duration_seconds"],
            "source": "首次导入",
            "operator": item["operator"],
            "note": item["note"],
            "at": _now(),
        }
        version["fingerprint"] = _version_fingerprint(project, version)
        materials[project] = {
            "project": project,
            "status": item["conclusion"],
            "current_version": 1,
            "versions": [version],
            "updated_at": version["at"],
        }
    report = {
        "演练编号": drill_id,
        "设备编号": device_id,
        "报告名称": name,
        "接收文件名": name,
        "content_digest": _digest(content),
        "materials": materials,
        "imported_at": _now(),
    }
    _refresh_fingerprint(report)
    return report


def _report_summary(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": report.get("id"),
        "演练编号": report.get("演练编号"),
        "设备编号": report.get("设备编号"),
        "报告名称": report.get("报告名称"),
        "接收文件名": report.get("接收文件名"),
        "content_digest": report.get("content_digest"),
        "fingerprint": report.get("fingerprint"),
        "imported_at": report.get("imported_at"),
        "status": report.get("status"),
        "项目结论": {
            project: (material.get("status"), material.get("current_version"))
            for project, material in (report.get("materials") or {}).items()
        },
        "source_history": [
            {"file_name": item.get("file_name"), "content_digest": item.get("content_digest"),
             "at": item.get("at")}
            for item in report.get("imports", [])
        ],
        "materials": {
            project: {
                "current_version": material.get("current_version"),
                "status": material.get("status"),
                "versions": material.get("versions", []),
            }
            for project, material in (report.get("materials") or {}).items()
        },
    }


def _find_report(report_id: Any) -> dict[str, Any]:
    report = store.find(REPORT_MODULE, int(report_id))
    if report is None:
        raise DrillError(f"演练报告 {report_id} 不存在")
    return report


def _todo(report: dict[str, Any]) -> dict[str, Any] | None:
    return next((row for row in store.rows(TODO_MODULE)
                 if row.get("演练编号") == report.get("演练编号")), None)


def _ensure_todo(report: dict[str, Any], acceptance: dict[str, Any] | None) -> dict[str, Any]:
    """回写设备待办；同一演练只保留一条待办。"""
    rows = store.rows(TODO_MODULE)
    todo = _todo(report)
    if todo is None:
        todo = {
            "id": _next_id(rows),
            "演练编号": report.get("演练编号"),
            "设备编号": report.get("设备编号"),
            "报告名称": report.get("报告名称"),
            "status": "待处理",
            "pending": True,
            "abnormal": False,
            "验收记录id": None,
            "验收清单": [],
            "验收结论": {},
            "问题项目": [],
            "可签收项目": [],
            "复测项目": [],
            "附注": "",
        }
        rows.append(todo)
    if acceptance is not None:
        todo["验收记录id"] = acceptance.get("id")
        items = acceptance.get("items", [])
        todo["验收清单"] = [dict(item) for item in items]
        todo["验收结论"] = {item["project"]: item["conclusion"] for item in items}
        todo["问题项目"] = [item["project"] for item in items
                          if not item.get("approved") or item.get("retest")]
        todo["可签收项目"] = [item["project"] for item in items if item.get("approved")]
        todo["复测项目"] = [item["project"] for item in items if item.get("retest")]
        todo["status"] = acceptance.get("status")
        todo["pending"] = acceptance.get("status") not in ("已结束", "已签收")
    else:
        for project, material in (report.get("materials") or {}).items():
            todo["验收结论"].setdefault(project, material.get("status"))
        todo["问题项目"] = [project for project, material in (report.get("materials") or {}).items()
                         if material.get("status") != PASS]
        todo["可签收项目"] = [project for project, material in (report.get("materials") or {}).items()
                         if material.get("status") == PASS]
        todo["复测项目"] = [project for project, material in (report.get("materials") or {}).items()
                         if material.get("status") == RETEST]
        todo["status"] = "待处理" if todo["问题项目"] else "可签收"
        todo["pending"] = bool(todo["问题项目"])
    todo["abnormal"] = bool(todo["问题项目"])
    todo["附注"] = _todo_note(todo)
    return todo


def _todo_note(todo: dict[str, Any]) -> str:
    parts = []
    if todo.get("复测项目"):
        parts.append("待复测项目：" + _join(todo["复测项目"]))
    elif item_retest := [item["project"] for item in todo.get("验收清单", []) if item.get("retest")]:
        parts.append("待复测项目：" + _join(item_retest))
    if todo.get("可签收项目"):
        parts.append("可签收项目：" + _join(todo["可签收项目"]))
    if todo.get("问题项目"):
        parts.append("需补测")
    return "；".join(parts)


def import_report(content: str, file_name: str = "", device_id: str | None = None) -> dict[str, Any]:
    """接收一份演练报告并按内容去重。

    * 同一内容（同演练 / 同设备 / 同轮材料）重复上传只保留一条依据；
    * 换文件名重传同一内容，仍归到同一条来源；
    * 报告不能绑定未同意的模拟设备，也不能改用另一台设备顶替。
    """
    payload = parse_report_content(content)
    requested_device = _text(device_id or payload.get("设备编号") or payload.get("device_id"))
    if requested_device:
        payload["设备编号"] = requested_device
    parsed = _build_report(payload, file_name, content)
    drill_id = parsed["演练编号"]
    device_id = parsed["设备编号"]
    consent, checklist, source = _device_consent(device_id)
    if source == "missing":
        raise DrillError(f"模拟设备 {device_id} 未登记，演练报告不能绑定")
    if not consent:
        raise DrillError(f"模拟设备 {device_id} 尚未同意，演练报告只能绑定已同意的模拟设备")
    missing_projects = [project for project in parsed["materials"] if project not in checklist]
    if missing_projects:
        raise DrillError(f"模拟设备 {device_id} 的验收清单不包含：{_join(missing_projects)}")

    with store.edit_many(REPORT_MODULE, ACCEPTANCE_MODULE, TODO_MODULE) as records:
        rows = records[REPORT_MODULE]
        existing = next((row for row in rows if row.get("演练编号") == drill_id), None)
        if existing is not None:
            if existing.get("设备编号") != device_id:
                raise DrillError(
                    f"演练 {drill_id} 已绑定模拟设备 {existing.get('设备编号')}，"
                    f"不能再绑定 {device_id}"
                )
            # 内容去重按摘要而不是“当前材料指纹”：入库后的更正、补测会改变
            # 指纹，但同一份文件重传仍然是同一个演练依据、同一条来源。
            previous = existing.get("content_digests") or []
            if existing.get("content_digest") == parsed["content_digest"] or parsed["content_digest"] in previous:
                return {"ok": True, "created": False, "duplicate": True,
                        "report": _report_summary(existing),
                        "message": f"演练报告与已有依据内容相同，未重复登记（依据 {existing['id']}）"}
            if existing.get("fingerprint") == parsed["fingerprint"]:
                return {"ok": True, "created": False, "duplicate": True,
                        "report": _report_summary(existing),
                        "message": f"演练报告与已有依据内容相同，未重复登记（依据 {existing['id']}）"}
            # 同一演练的更新材料：只刷新未变更的项目版本，保留已独立批准的项目。
            merged = dict(existing)
            merged["materials"] = existing.get("materials") or {}
            for project, material in parsed["materials"].items():
                if project not in merged["materials"]:
                    merged["materials"][project] = material
                    continue
                current = merged["materials"][project]
                incoming = material["versions"][0]
                if _item_matches_current(current, incoming["conclusion"], incoming["duration_seconds"]):
                    continue
                record = _bump_material(merged, project, incoming["conclusion"],
                                        incoming["duration_seconds"], "报告更新",
                                        incoming["operator"], incoming["note"])
                pending = _latest_acceptance(merged)
                if pending is not None and pending.get("status") != "已结束":
                    # 更新报告里的新材料版本尚未经过本轮验收，不能直接沿用通过；
                    # 已冻结的结论和用时保留为依据，同时把该项目推入复测。
                    _apply_correction_to_acceptance(pending, project, incoming["conclusion"],
                                                    record, force_retest=True)
            merged["报告名称"] = parsed["报告名称"]
            merged["接收文件名"] = file_name or parsed["接收文件名"]
            merged["last_imported_at"] = _now()
            merged["content_digest"] = parsed["content_digest"]
            merged.setdefault("content_digests", []).append(parsed["content_digest"])
            merged.setdefault("imports", []).append({
                "content_digest": parsed["content_digest"],
                "file_name": file_name or parsed["接收文件名"],
                "at": _now(),
                "duplicate": False,
            })
            _refresh_fingerprint(merged)
            existing.clear()
            existing.update(merged)
            _ensure_todo(existing, _latest_acceptance(existing))
            return {"ok": True, "created": False, "duplicate": False,
                    "report": _report_summary(existing),
                    "message": f"演练报告已并入已有依据 {existing['id']}，未新增来源"}

        report = dict(parsed)
        report["id"] = _next_id(rows)
        report["status"] = "已接收"
        report["imports"] = [{
            "content_digest": report["content_digest"],
            "file_name": file_name or report["接收文件名"],
            "at": _now(),
            "duplicate": False,
        }]
        rows.append(report)
        _ensure_todo(report, None)
        return {"ok": True, "created": True, "duplicate": False,
                "report": _report_summary(report),
                "message": f"演练报告已接收，依据 {report['id']} 绑定模拟设备 {device_id}"}


def _item_matches_current(material: dict[str, Any], conclusion: str, duration: Any) -> bool:
    current, _ = _version(material, None)
    return (current is not None
            and current.get("conclusion") == conclusion
            and current.get("duration_seconds") == duration)


def open_reports(drill_id: str | None = None, device_id: str | None = None) -> list[dict[str, Any]]:
    rows = [row for row in store.rows(REPORT_MODULE)
            if (drill_id is None or row.get("演练编号") == drill_id)
            and (device_id is None or row.get("设备编号") == device_id)]
    return [_report_summary(row) for row in rows]


def report_detail(report_id: int) -> dict[str, Any]:
    report = _find_report(report_id)
    summary = _report_summary(report)
    summary["todo"] = _todo(report)
    return summary


def _target_drill(drill_id: str, device_id: str) -> dict[str, Any]:
    report = next((row for row in store.rows(REPORT_MODULE)
                   if row.get("演练编号") == drill_id), None)
    if report is None:
        raise DrillError(f"演练 {drill_id} 没有已接收的报告")
    if report.get("设备编号") != device_id:
        raise DrillError(f"演练 {drill_id} 绑定的是模拟设备 {report.get('设备编号')}，不是 {device_id}")
    return report


def submit_correction(drill_id: str, device_id: str, project: str, conclusion: Any,
                      duration: Any = None, operator: str = "", note: str = "",
                      version: Any = None, correction_id: str | None = None,
                      force_version_retest: bool = True) -> dict[str, Any]:
    """检测员送更正：只改被更正的项目，已独立批准的项目保持原结论。"""
    project = normalize_project(project)
    if project is None:
        raise DrillError(f"无法识别更正项目「{project}」")
    normalized = normalize_conclusion(conclusion)
    if normalized is None:
        raise DrillError("更正结论应为 通过 / 待复测 / 未通过")
    with store.edit_many(REPORT_MODULE, ACCEPTANCE_MODULE, TODO_MODULE) as records:
        report = _target_drill(drill_id, device_id)
        material = _material(report, project)
        if material is None:
            raise DrillError(f"演练 {drill_id} 的报告没有项目「{project}」")
        current, current_version = _version(material, None)
        current_duration = current.get("duration_seconds") if current else None
        if normalized == PASS and duration is not None:
            current_duration = parse_duration(duration)
        elif normalized == PASS and current_duration is None:
            raise DrillError(f"项目「{project}」通过更正必须带用时")
        if normalized in (RETEST, FAIL):
            current_duration = None
        requested_version = _as_version(version)
        if requested_version is not None and requested_version < (material.get("current_version") or 0):
            # 明确修改历史版本：视为对“该轮材料”的更正，新版本以最新轮次入账。
            pass
        if (current is not None and _item_matches_current(material, normalized, current_duration)
                and requested_version is None):
            return {"ok": True, "duplicate": True, "report": _report_summary(report),
                    "acceptance": _latest_acceptance(report), "todo": _todo(report),
                    "message": (f"更正 {correction_id} 已记录，未重复入账" if correction_id
                                else f"{project}当前已是{normalized}，未重复入账")}
        operator = _text(operator) or "检测员"
        record = _bump_material(report, project, normalized, current_duration,
                                "检测员更正", operator, _text(note))
        if correction_id:
            material.setdefault("corrections", {})[correction_id] = record["version"]
        record["correction_id"] = correction_id
        report.setdefault("corrections", []).append({
            "correction_id": correction_id, "project": project,
            "conclusion": normalized, "version": record["version"],
            "operator": operator, "note": _text(note), "at": record["at"],
        })
        _refresh_fingerprint(report)

        acceptance = _latest_acceptance(report)
        todo = _ensure_todo(report, acceptance)
        if acceptance is not None and acceptance.get("status") != "已结束":
            _apply_correction_to_acceptance(acceptance, project, normalized, record)
            _ensure_todo(report, acceptance)

        return {"ok": True, "duplicate": False, "report": _report_summary(report),
                "acceptance": acceptance, "todo": todo,
                "message": f"{project}已更正为{normalized}（材料版本 v{record['version']}）"}


def _latest_acceptance(report: dict[str, Any]) -> dict[str, Any] | None:
    candidates = [row for row in store.rows(ACCEPTANCE_MODULE)
                  if row.get("演练编号") == report.get("演练编号")]
    return max(candidates, key=lambda row: int(row.get("id", 0)), default=None)


def _apply_correction_to_acceptance(acceptance: dict[str, Any], project: str,
                                    conclusion: str, record: dict[str, Any],
                                    force_retest: bool = False) -> None:
    for item in acceptance.get("items", []):
        if item.get("project") != project:
            continue
        # force_retest 表示“材料在本轮验收之后又变了”，即使新结论是通过，
        # 也必须重新走一轮验收，不能拿未验收的材料直接签收。
        open_retest = conclusion == RETEST or force_retest
        superseded = conclusion != PASS or force_retest
        if item.get("approved") and superseded:
            item["superseded"] = True
            item["approved_at_acceptance"] = item.get("conclusion")
        if superseded:
            item["approved"] = False
            item["可签收"] = False
        item["gate_status"] = ("待复测" if open_retest
                               else "可签收" if conclusion == PASS else "未通过")
        item["retest"] = open_retest
        item["retest_version"] = record.get("version") if open_retest else None
        item["latest_material"] = {
            "project": project, "version": record.get("version"),
            "conclusion": conclusion, "duration_seconds": record.get("duration_seconds"),
            "fingerprint": record.get("fingerprint"),
        }
        item["correction_at"] = record.get("at")
        item["correction_conclusion"] = conclusion
    acceptance["可签收项目"] = [item["project"] for item in acceptance.get("items", [])
                             if item.get("approved")]
    acceptance["复测项目"] = [item["project"] for item in acceptance.get("items", [])
                         if item.get("retest")]
    acceptance["问题项目"] = [item["project"] for item in acceptance.get("items", [])
                         if not item.get("approved") or item.get("retest")]
    acceptance["has_open_retest"] = bool(acceptance["复测项目"])
    acceptance["updated_at"] = _now()


def _acceptance_for(report: dict[str, Any]) -> dict[str, Any] | None:
    return _latest_acceptance(report)


def _freeze_item(report: dict[str, Any], project: str, device_id: str) -> dict[str, Any]:
    material = _material(report, project)
    if material is None:
        raise DrillError(f"演练报告缺少项目「{project}」的材料，无法验收")
    current, version_no = _version(material, None)
    if current is None:
        raise DrillError(f"项目「{project}」没有可用的材料版本")
    conclusion = current.get("conclusion")
    return {
        "project": project,
        "设备编号": device_id,
        "演练编号": report.get("演练编号"),
        "report_id": report.get("id"),
        "accepted_version": version_no,
        "conclusion": conclusion,
        "duration_seconds": current.get("duration_seconds"),
        "fingerprint": current.get("fingerprint"),
        "approved": conclusion == PASS,
        "gate_status": "可签收" if conclusion == PASS else ("待复测" if conclusion == RETEST else "未通过"),
        "retest": conclusion == RETEST,
        "可签收": conclusion == PASS,
        "frozen_at": _now(),
    }


def accept_device(drill_id: str, device_id: str, *, checklist: list[Any] | None = None,
                  items: list[dict[str, Any]] | None = None, operator: str = "设备经办人",
                  request_message_id: str | None = None, remark: str = "") -> dict[str, Any]:
    """设备经办人受理整次验收；用模拟设备验收清单逐项校验并回写设备待办。

    已受理但回包未返回时，重试同一验收只返回原受理回执，不会生成第二条
    验收记录，也不会把已冻结的项目改写到另一台设备或另一个材料版本。
    """
    with store.edit_many(REPORT_MODULE, ACCEPTANCE_MODULE, TODO_MODULE) as records:
        report = _target_drill(drill_id, device_id)
        consent, allowed, source = _device_consent(device_id)
        if not consent:
            raise DrillError(f"模拟设备 {device_id} 尚未同意，不能受理验收")
        declared = [normalize_project(item) for item in (checklist or [])]
        declared = [item for item in declared if item]
        if declared and not set(declared).issubset(set(allowed)):
            extra = _join([str(item) for item in declared if item not in allowed])
            raise DrillError(f"项目{extra}不在模拟设备 {device_id} 的验收清单内，不能验收")
        if items:
            requested = []
            for item in items:
                project = normalize_project(item.get("project") or item.get("项目"))
                if project is None:
                    raise DrillError(
                        f"无法识别验收项目「{_text(item.get('project') or item.get('项目'))}」，"
                        f"模拟设备 {device_id} 的清单只有：{_join(allowed)}"
                    )
                requested.append(project)
            if requested and not set(requested).issubset(set(allowed)):
                unknown = _join([item for item in requested if item not in allowed])
                raise DrillError(f"模拟设备 {device_id} 的验收清单不包含请求的项目：{unknown}")

        existing = _acceptance_for(report)
        if existing is not None and existing.get("status") == "已结束":
            _ensure_todo(report, existing)
            return {"ok": True, "duplicate": True, "created": False,
                    "acceptance": existing, "todo": _todo(report),
                    "message": f"验收 {existing['id']} 已结束，本次未生成新验收记录"}
        if existing is not None and existing.get("status") != "已结束":
            if existing.get("设备编号") != device_id:
                raise DrillError(f"演练 {drill_id} 的验收已关联模拟设备 {existing.get('设备编号')}")
            if request_message_id and existing.get("request_message_id") == request_message_id:
                _ensure_todo(report, existing)
                return {"ok": True, "duplicate": True, "created": False,
                        "acceptance": existing, "todo": _todo(report),
                        "message": f"验收 {existing['id']} 此前已受理，回执已补发；"
                                   f"{_join(existing.get('复测项目') or []) or '无'}项目在复测待办"}
            # 同一演练只允许一条未结束的验收记录：再次提交视为对已受理验收的补发。
            _ensure_todo(report, existing)
            return {"ok": True, "duplicate": True, "created": False,
                    "acceptance": existing, "todo": _todo(report),
                    "message": f"验收 {existing['id']} 已在受理中，本次未生成新记录；"
                               f"待办可核对{_join(existing.get('复测项目') or ['无'])}补测情况"}

        frozen = []
        for project in allowed:
            frozen.append(_freeze_item(report, project, device_id))
        acceptance = {
            "id": _next_id(records[ACCEPTANCE_MODULE]),
            "演练编号": drill_id,
            "设备编号": device_id,
            "report_id": report.get("id"),
            "report_fingerprint": report.get("fingerprint"),
            "request_message_id": request_message_id,
            "operator": operator,
            "remark": remark,
            "items": frozen,
            "验收清单": [project for project in allowed],
            "status": "已受理",
            "pending": True,
            "abnormal": False,
            "accepted_at": _now(),
            "updated_at": _now(),
        }
        acceptance["可签收项目"] = [item["project"] for item in frozen if item["gate_status"] == "可签收"]
        acceptance["复测项目"] = [item["project"] for item in frozen if item["retest"]]
        acceptance["问题项目"] = [item["project"] for item in frozen if item["gate_status"] != "可签收"]
        acceptance["has_open_retest"] = bool(acceptance["复测项目"])
        records[ACCEPTANCE_MODULE].append(acceptance)
        report["status"] = "已进入验收"
        report["acceptance_id"] = acceptance["id"]
        todo = _ensure_todo(report, acceptance)
        return {"ok": True, "duplicate": False, "created": True,
                "acceptance": acceptance, "todo": todo,
                "message": f"验收 {acceptance['id']} 已受理；可签收项目：{_join(acceptance['可签收项目']) or '无'}；"
                           f"待复测项目：{_join(acceptance['复测项目']) or '无'}"}


def acceptance_detail(drill_id: str | None = None, device_id: str | None = None) -> list[dict[str, Any]]:
    rows = [row for row in store.rows(ACCEPTANCE_MODULE)
            if (drill_id is None or row.get("演练编号") == drill_id)
            and (device_id is None or row.get("设备编号") == device_id)]
    return rows


def todo_board(drill_id: str | None = None) -> list[dict[str, Any]]:
    rows = [row for row in store.rows(TODO_MODULE)
            if drill_id is None or row.get("演练编号") == drill_id]
    return rows


def _find_acceptance(drill_id: str, device_id: str) -> dict[str, Any]:
    acceptance = next((row for row in store.rows(ACCEPTANCE_MODULE)
                       if row.get("演练编号") == drill_id), None)
    if acceptance is None:
        raise DrillError(f"演练 {drill_id} 尚未受理设备验收")
    if acceptance.get("设备编号") != device_id:
        raise DrillError(f"演练 {drill_id} 的验收关联模拟设备 {acceptance.get('设备编号')}，不是 {device_id}")
    return acceptance


def submit_retest(drill_id: str, device_id: str, project: str, *,
                  conclusion: Any = PASS, duration: Any = None, operator: str = "检测员",
                  note: str = "", version: Any = None) -> dict[str, Any]:
    """补测：只有被更正 / 未通过的项目才能补测，补测材料进入该项目新版本。"""
    project = normalize_project(project)
    if project is None:
        raise DrillError(f"无法识别补测项目「{project}」")
    normalized = normalize_conclusion(conclusion) or PASS
    if normalized == PASS and parse_duration(duration) is None:
        raise DrillError(f"{project}补测通过必须带用时")
    with store.edit_many(REPORT_MODULE, ACCEPTANCE_MODULE, TODO_MODULE) as records:
        report = _target_drill(drill_id, device_id)
        acceptance = _find_acceptance(drill_id, device_id)
        item = next((item for item in acceptance.get("items", []) if item.get("project") == project), None)
        if item is None:
            raise DrillError(f"验收清单没有项目「{project}」，不能补测")
        if normalized == PASS and not (item.get("retest") or item.get("conclusion") not in (PASS, None)):
            raise DrillError(f"项目「{project}」没有待复测事项，不能补测后记为通过")
        if version is not None and _as_version(version) not in (item.get("accepted_version"),
                                                                item.get("retest_version")):
            raise DrillError(f"补测版本 {version} 不是本轮验收受理的 {project} 材料版本")
        duration_value = parse_duration(duration)
        record = _bump_material(report, project, normalized, duration_value,
                                "补测", _text(operator) or "检测员", _text(note))
        _refresh_fingerprint(report)
        item["retest"] = normalized == RETEST
        item["retest_version"] = record["version"] if normalized == RETEST else None
        item["retest_record"] = {
            "version": record["version"], "conclusion": normalized,
            "duration_seconds": duration_value, "operator": record.get("operator"),
            "at": record.get("at"),
        }
        if normalized == PASS:
            item["gate_status"] = "可签收"
            item["approved"] = True
        elif normalized == RETEST:
            item["gate_status"] = "待复测"
        else:
            item["gate_status"] = "未通过"
        acceptance["复测项目"] = [entry["project"] for entry in acceptance.get("items", [])
                                 if entry.get("retest")]
        acceptance["可签收项目"] = [entry["project"] for entry in acceptance.get("items", [])
                                 if entry.get("gate_status") == "可签收"]
        acceptance["问题项目"] = [entry["project"] for entry in acceptance.get("items", [])
                                 if entry.get("gate_status") != "可签收"]
        acceptance["has_open_retest"] = bool(acceptance["复测项目"])
        acceptance["updated_at"] = _now()
        todo = _ensure_todo(report, acceptance)
        return {"ok": True, "report": _report_summary(report), "acceptance": acceptance, "todo": todo,
                "message": f"{project}补测已入账（v{record['version']}，{normalized}）"}


def _history(report: dict[str, Any], project: str) -> list[dict[str, Any]]:
    material = _material(report, project) or {}
    return [dict(record) for record in material.get("versions", [])]


def item_evidence(drill_id: str, device_id: str, project: str,
                  accepted_version: Any = None, report_id: Any = None) -> dict[str, Any]:
    """核对某项目在受理时冻结的依据，并拒绝另一台设备 / 另一版本冒领通过。"""
    project = normalize_project(project)
    if project is None:
        raise DrillError(f"无法识别项目「{project}」")
    report = _target_drill(drill_id, device_id)
    acceptance = _find_acceptance(drill_id, device_id)
    item = next((item for item in acceptance.get("items", []) if item.get("project") == project), None)
    if item is None:
        raise DrillError(f"验收清单没有项目「{project}」")
    if report_id is not None and int(report_id) != int(item.get("report_id")):
        raise DrillError(f"报告 {report_id} 不是项目「{project}」受理时采用的报告 {item.get('report_id')}")
    if accepted_version is not None:
        requested = _as_version(accepted_version)
        if requested != int(item.get("accepted_version")):
            raise DrillError(f"项目「{project}」受理版本是 v{item.get('accepted_version')}，"
                             f"不能用 v{accepted_version} 记通过")
    frozen = next((_version(material, int(item.get("accepted_version")))[0]
                   for material in [_material(report, project)] if material), None)
    if frozen is None:
        raise DrillError(f"项目「{project}」受理版本 v{item.get('accepted_version')} 在报告中不存在")
    if frozen.get("fingerprint") != item.get("fingerprint"):
        raise DrillError(f"项目「{project}」受理时的材料指纹已对不上，不能据以记通过")
    return {
        "project": project,
        "设备编号": device_id,
        "演练编号": drill_id,
        "report_id": item.get("report_id"),
        # 受理时冻结的同轮材料：结论、用时和指纹一起存证。
        "accepted_version": item.get("accepted_version"),
        "conclusion": item.get("conclusion"),
        "duration_seconds": item.get("duration_seconds"),
        "gate_status": item.get("gate_status"),
        "frozen_fingerprint": item.get("fingerprint"),
        # 结束验收时签收依据落在的最终同轮材料（未结束时为空）。
        "signed": {
            "version": item.get("signed_version"),
            "conclusion": item.get("signed_conclusion"),
            "duration_seconds": item.get("signed_duration_seconds"),
            "fingerprint": item.get("signed_fingerprint"),
            "source": item.get("signed_source"),
        },
        "history": _history(report, project),
        "report_history": [
            {"version": record.get("version"), "conclusion": record.get("conclusion"),
             "duration_seconds": record.get("duration_seconds"), "source": record.get("source"),
             "at": record.get("at"), "fingerprint": record.get("fingerprint")}
            for record in _history(report, project)
        ],
    }


def finish_acceptance(drill_id: str, device_id: str, *, checks: list[dict[str, Any]] | None = None,
                      operator: str = "设备经办人", remark: str = "") -> dict[str, Any]:
    """结束设备验收：逐项复核历史依据，仍有待复测或版本对不上的项目不许通过。"""
    with store.edit_many(REPORT_MODULE, ACCEPTANCE_MODULE, TODO_MODULE) as records:
        report = _target_drill(drill_id, device_id)
        acceptance = _find_acceptance(drill_id, device_id)
        if acceptance.get("status") == "已结束":
            return {"ok": True, "duplicate": True, "acceptance": acceptance,
                    "todo": _ensure_todo(report, acceptance),
                    "message": f"验收 {acceptance['id']} 已结束，回执已补发"}

        # 复核只针对“当时受理的那一轮材料”：项目必须已在本轮验收中批准，
        # 补测通过的项目在结束时把依据推进到补测版本，但历史轮次全部保留。
        accepted = {item["project"]: item for item in acceptance.get("items", [])}
        for check in checks or []:
            project = normalize_project(check.get("project") or check.get("项目"))
            if project is None:
                raise DrillError(f"无法识别复核项目「{check.get('project')}」")
            if check.get("device_id") and _text(check.get("device_id")) != device_id:
                raise DrillError(f"项目「{project}」不能用模拟设备 {check.get('device_id')} 的结论记通过")
            item = accepted.get(project)
            if item is None:
                raise DrillError(f"验收清单没有项目「{project}」")
            if not item.get("approved"):
                raise DrillError(f"项目「{project}」尚未通过本轮验收，不能结束")
            if check.get("report_id") is not None and int(check["report_id"]) != int(item.get("report_id")):
                raise DrillError(f"项目「{project}」不能用报告 {check['report_id']} 记通过")
            current, current_version = _version(_material(report, project) or {}, None)
            if check.get("accepted_version") is not None and (
                    _as_version(check["accepted_version"]) != int(current_version or 0)):
                raise DrillError(f"项目「{project}」当前采用的同轮材料是 v{current_version}，"
                                 f"不能用 v{check['accepted_version']} 记通过")
        open_items = [item for item in acceptance.get("items", [])
                      if not item.get("approved") or item.get("retest")]
        if open_items:
            names = _join([f"{item['project']}（{item.get('gate_status')}）" for item in open_items])
            raise DrillError(f"还有未完成项目：{names}，验收不能结束")

        # 结束前把每个项目的签收依据落在最近一轮已采用的同轮材料上。
        for project, item in accepted.items():
            material = _material(report, project)
            current, current_version = _version(material, None) if material else (None, None)
            if current is None or current.get("conclusion") != PASS:
                raise DrillError(f"项目「{project}」当前材料尚未通过，不能结束验收")
            item["signed_version"] = current_version
            item["signed_conclusion"] = current.get("conclusion")
            item["signed_duration_seconds"] = current.get("duration_seconds")
            item["signed_fingerprint"] = current.get("fingerprint")
            item["signed_source"] = current.get("source")
        acceptance["status"] = "已结束"
        acceptance["pending"] = False
        acceptance["closed_at"] = _now()
        acceptance["operator"] = _text(operator) or acceptance.get("operator")
        acceptance["remark"] = _text(remark) or acceptance.get("remark")
        acceptance["updated_at"] = _now()
        report["status"] = "已验收"
        _refresh_fingerprint(report)
        todo = _ensure_todo(report, acceptance)
        return {"ok": True, "acceptance": acceptance, "todo": todo,
                "message": f"验收 {acceptance['id']} 已结束，全部项目可签收"}


def open_devices() -> list[dict[str, Any]]:
    """模拟设备台账：同意状态与验收清单，供接线前核对。"""
    devices = []
    for row in store.rows(DEVICE_MODULE):
        devices.append({
            "设备编号": row.get("设备编号"),
            "设备名称": row.get("设备名称"),
            "同意状态": row.get("同意状态") or row.get("状态"),
            "验收清单": row.get("验收清单") or list(PROJECTS),
            "可绑定报告": (_text(row.get("同意状态") or row.get("状态")) == "已同意"),
        })
    return devices
