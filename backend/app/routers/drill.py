"""恢复演练接口：报告接收、更正、设备验收、补测、结束验收与依据核对。

沿用工作台的动作回执约定：业务拒绝返回 200 + `{ok:false, message}`，
由前端直接展示，不把可纠正的业务问题做成 5xx。
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from fastapi import APIRouter, File, Form, Query, Request, UploadFile

from app.services.drill import (
    DrillError,
    accept_device,
    acceptance_detail,
    finish_acceptance,
    import_report,
    item_evidence,
    open_devices,
    open_reports,
    report_detail,
    submit_correction,
    submit_retest,
    todo_board,
)

router = APIRouter(prefix="/api/drill", tags=["恢复演练"])


def _reply(action, *args, **kwargs) -> dict[str, Any]:
    try:
        return {"ok": True, **action(*args, **kwargs)}
    except DrillError as error:
        return {"ok": False, "message": str(error)}
    except sqlite3.OperationalError as error:
        if "locked" in str(error).lower():
            return {"ok": False, "message": "其他操作正在提交本次演练，请稍后重试"}
        raise


@router.post("/reports/import")
async def upload_report(
    file: UploadFile = File(...),
    device_id: str | None = Form(default=None),
    drill_id: str | None = Form(default=None),
) -> dict[str, Any]:
    """接收演练报告文件。内容相同（含改文件名）只登记一条演练依据。"""
    raw = await file.read()
    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError:
        content = raw.decode("gb18030", errors="replace")
    name = file.filename or ""
    if drill_id:
        content = f"演练编号: {drill_id}\n" + content
    return _reply(import_report, content, file_name=name, device_id=device_id)


@router.post("/reports")
async def receive_report(request: Request) -> dict[str, Any]:
    """接收演练报告正文（JSON），供系统对接或重传使用。"""
    payload = await request.json()
    content = payload.get("content")
    if content is None:
        content = payload.get("report")
    if not isinstance(content, str):
        content = json.dumps(payload, ensure_ascii=False)
    return _reply(
        import_report,
        content,
        file_name=payload.get("file_name") or payload.get("报告名称") or "",
        device_id=payload.get("device_id") or payload.get("设备编号"),
    )


@router.get("/reports")
def list_reports(
    drill_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
) -> dict[str, Any]:
    return {"ok": True, "items": open_reports(drill_id, device_id)}


@router.get("/reports/{report_id}")
def get_report(report_id: int) -> dict[str, Any]:
    return _reply(report_detail, report_id)


@router.post("/corrections")
async def receive_correction(request: Request) -> dict[str, Any]:
    payload = await request.json()
    return _reply(
        submit_correction,
        payload.get("drill_id") or payload.get("演练编号") or "",
        payload.get("device_id") or payload.get("设备编号") or "",
        payload.get("project") or payload.get("项目") or "",
        payload.get("conclusion") or payload.get("结论") or payload.get("result"),
        payload.get("duration") or payload.get("duration_seconds") or payload.get("用时秒"),
        operator=payload.get("operator") or payload.get("operator_name") or payload.get("经办人") or "",
        note=payload.get("note") or payload.get("remarks") or "",
        version=payload.get("version") or payload.get("material_version"),
        correction_id=payload.get("correction_id") or payload.get("id"),
    )


@router.post("/acceptances")
async def submit_acceptance(request: Request) -> dict[str, Any]:
    payload = await request.json()
    return _reply(
        accept_device,
        payload.get("drill_id") or payload.get("演练编号") or "",
        payload.get("device_id") or payload.get("设备编号") or "",
        checklist=payload.get("checklist") or payload.get("验收清单"),
        items=payload.get("items") or payload.get("项目"),
        operator=payload.get("operator") or payload.get("经办人") or "设备经办人",
        request_message_id=payload.get("request_message_id") or payload.get("message_id"),
        remark=payload.get("remark") or payload.get("remarks") or "",
    )


@router.get("/acceptances")
def list_acceptances(
    drill_id: str | None = Query(default=None),
    device_id: str | None = Query(default=None),
) -> dict[str, Any]:
    return {"ok": True, "items": acceptance_detail(drill_id, device_id)}


@router.post("/retests")
async def receive_retest(request: Request) -> dict[str, Any]:
    payload = await request.json()
    return _reply(
        submit_retest,
        payload.get("drill_id") or payload.get("演练编号") or "",
        payload.get("device_id") or payload.get("设备编号") or "",
        payload.get("project") or payload.get("项目") or "",
        conclusion=payload.get("conclusion") or payload.get("结论") or "通过",
        duration=payload.get("duration") or payload.get("duration_seconds") or payload.get("用时秒"),
        operator=payload.get("operator") or payload.get("operator_name") or payload.get("检测员") or "检测员",
        note=payload.get("note") or payload.get("remarks") or "",
        version=payload.get("version") or payload.get("material_version"),
    )


@router.post("/acceptances/finish")
async def finish(request: Request) -> dict[str, Any]:
    payload = await request.json()
    return _reply(
        finish_acceptance,
        payload.get("drill_id") or payload.get("演练编号") or "",
        payload.get("device_id") or payload.get("设备编号") or "",
        checks=payload.get("checks") or payload.get("items"),
        operator=payload.get("operator") or payload.get("经办人") or "设备经办人",
        remark=payload.get("remark") or payload.get("remarks") or "",
    )


@router.get("/evidence")
def evidence(
    drill_id: str = Query(...),
    device_id: str = Query(...),
    project: str = Query(...),
    accepted_version: str | None = Query(default=None),
    report_id: int | None = Query(default=None),
) -> dict[str, Any]:
    return _reply(item_evidence, drill_id, device_id, project,
                  accepted_version=accepted_version, report_id=report_id)


@router.get("/devices")
def list_devices() -> dict[str, Any]:
    return {"ok": True, "items": open_devices()}


@router.get("/todos")
def list_todos(drill_id: str | None = Query(default=None)) -> dict[str, Any]:
    return {"ok": True, "items": todo_board(drill_id)}
