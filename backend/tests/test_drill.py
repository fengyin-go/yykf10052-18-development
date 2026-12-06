"""恢复演练：报告接收、更正、设备验收与设备待办衔接。

覆盖需求中的关键不变量：
* M5 收到同一演练的读槽记录与用时材料，第一次报告通过且用时 12 秒；
* 受理后检测员更正用时为待复测，已独立批准的读槽结论不受影响；
* 报告只能绑定已同意的模拟设备；M5 的报告传到 M6 不增加 M6 的验收资格；
* 重复导入（含改文件名）只记一条演练依据；
* 已验收项目的结论和用时来自受理时采用的同轮材料；
* 更正与验收同时提交时，读槽结论仍与原设备关联；
* 补测后结束验收，历史依据可查，另一台设备 / 另一版本用时不能记过关。
"""

from __future__ import annotations

import json
import threading

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import drill
from app.store import store

DRILL = "DRILL-M5-001"
SLOT = "恢复读槽"
TIME = "恢复用时"


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """每个用例一个空库，避免演练账本互相污染。"""
    db = tmp_path / "drill.sqlite3"
    monkeypatch.setattr(store, "path", db)
    with store.connect() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)")
        conn.executemany(
            "INSERT OR IGNORE INTO modules VALUES (?,?)",
            [(name, json.dumps(rows, ensure_ascii=False)) for name, rows in __import__(
                "app.seed", fromlist=["SEED_ROWS"]).SEED_ROWS.items()],
        )
    return TestClient(app)


def report_body(duration: int = 12, drill_id: str = DRILL, device_id: str = "M5") -> str:
    return json.dumps(
        {
            "演练编号": drill_id,
            "设备编号": device_id,
            "报告名称": "M5 恢复演练报告",
            "items": {
                SLOT: {"结论": "通过", "备注": "读槽读取正常"},
                TIME: {"结论": "通过", "用时秒": duration},
            },
        },
        ensure_ascii=False,
    )


def upload(client, content: str, name: str = "M5报告.json", **data):
    return client.post(
        "/api/drill/reports/import",
        files={"file": (name, content.encode("utf-8"), "application/json")},
        data=data,
    ).json()


def import_first(client) -> dict:
    result = upload(client, report_body())
    assert result["ok"], result.get("message")
    return result["report"]


def accept(client, message_id: str | None = None) -> dict:
    payload = {"drill_id": DRILL, "device_id": "M5"}
    if message_id:
        payload["request_message_id"] = message_id
    return client.post("/api/drill/acceptances", json=payload).json()


def correct(client, project: str, conclusion: str, **extra) -> dict:
    payload = {"drill_id": DRILL, "device_id": "M5", "project": project, "conclusion": conclusion}
    payload.update(extra)
    return client.post("/api/drill/corrections", json=payload).json()


def retest(client, project: str, duration: float) -> dict:
    return client.post("/api/drill/retests", json={
        "drill_id": DRILL, "device_id": "M5", "project": project,
        "conclusion": "通过", "duration": duration,
    }).json()


def finish(client, **payload) -> dict:
    body = {"drill_id": DRILL, "device_id": "M5"}
    body.update(payload)
    return client.post("/api/drill/acceptances/finish", json=body).json()


def items_of(acceptance: dict) -> dict[str, dict]:
    return {item["project"]: item for item in acceptance["items"]}


class TestReportImport:
    def test_first_report_has_slot_and_12_seconds(self, client):
        report = import_first(client)
        assert report["设备编号"] == "M5"
        assert report["项目结论"][SLOT] == ["通过", 1]
        assert report["项目结论"][TIME] == ["通过", 1]
        assert report["materials"][TIME]["versions"][0]["duration_seconds"] == 12

    def test_same_content_renamed_still_one_source(self, client):
        import_first(client)
        again = upload(client, report_body(), name="M5报告-改名.json")
        assert again["ok"] and again["duplicate"]
        assert again["report"]["id"] == 1
        assert len(drill.open_reports()) == 1
        # 来源历史只列同一份文件内容对应的记录，不新增第二条依据。
        assert len(again["report"]["source_history"]) == 1

    def test_report_only_binds_consented_sim_device(self, client):
        import_first(client)
        blocked = upload(client, report_body(device_id="M6"), name="M6.json")
        assert not blocked["ok"]
        assert "尚未同意" in blocked["message"]
        # 也不能用表单覆盖的方式把同一演练改绑到 M6。
        rebound = upload(client, report_body(), name="M5转M6.json", device_id="M6")
        assert not rebound["ok"]
        assert "尚未同意" in rebound["message"]
        assert "M6" not in [row["设备编号"] for row in drill.open_reports()]

    def test_assigned_device_conflict_is_rejected(self, client):
        import_first(client)
        conflict = upload(client, report_body(drill_id=DRILL, device_id="M6"), name="conflict.json")
        assert not conflict["ok"]

    def test_reimport_after_correction_is_not_a_new_source(self, client):
        import_first(client)
        accept(client)
        correct(client, TIME, "待复测", correction_id="C-1")
        retest(client, TIME, 10)
        finish(client)
        again = upload(client, report_body(), name="终版.pdf")
        assert again["duplicate"]
        assert len(drill.open_reports()) == 1
        # 更正 / 补测改变的是材料版本，不会凭空多出报告依据。
        assert len(drill.open_reports()[0]["materials"][TIME]["versions"]) == 3


class TestCorrection:
    def test_correction_only_changes_time_and_slot_stays_approved(self, client):
        import_first(client)
        accepted = accept(client)["acceptance"]
        assert accepted["可签收项目"] == [SLOT, TIME]

        corrected = correct(client, TIME, "待复测", correction_id="C-1")
        assert corrected["ok"]
        items = items_of(corrected["acceptance"])
        # 已独立批准的读槽项目保持原结论和原设备关联。
        assert items[SLOT]["approved"] is True
        assert items[SLOT]["conclusion"] == "通过"
        assert items[SLOT]["设备编号"] == "M5"
        # 用时项目进入复测待办，但受理时冻结的 12 秒仍作为历史依据保留。
        assert items[TIME]["retest"] is True
        assert items[TIME]["gate_status"] == "待复测"
        assert items[TIME]["conclusion"] == "通过"
        assert items[TIME]["duration_seconds"] == 12
        todo = corrected["todo"]
        assert todo["复测项目"] == [TIME]
        assert todo["可签收项目"] == [SLOT]
        assert "待复测" in todo["附注"]

    def test_repeating_same_correction_does_not_stack_versions(self, client):
        import_first(client)
        correct(client, TIME, "待复测", correction_id="C-1")
        repeat = correct(client, TIME, "待复测", correction_id="C-1")
        assert repeat["ok"] and repeat.get("duplicate")
        versions = drill.report_detail(1)["materials"][TIME]["versions"]
        assert len(versions) == 2

    def test_missing_slot_is_not_affected_by_time_correction(self, client):
        import_first(client)
        accept(client)
        correct(client, TIME, "待复测", correction_id="C-2")
        evidence = client.get("/api/drill/evidence", params={
            "drill_id": DRILL, "device_id": "M5", "project": SLOT,
        }).json()
        assert evidence["ok"]
        assert evidence["accepted_version"] == 1
        assert evidence["conclusion"] == "通过"
        assert len(evidence["history"]) == 1


class TestReportRevision:
    def test_later_report_version_forces_retest_on_open_acceptance(self, client):
        import_first(client)
        accept(client)
        # 新一版报告把用时改成 14 秒；即使新结论仍是“通过”，它也没有经过
        # 本轮验收，只能作为新材料，用时项目必须重新进入复测。
        revised = upload(client, report_body(duration=14), name="M5报告-更新.json")
        assert revised["ok"] and not revised["duplicate"]
        todo = client.get("/api/drill/todos", params={"drill_id": DRILL}).json()["items"][0]
        assert todo["复测项目"] == [TIME]
        time_item = next(item for item in todo["验收清单"] if item["project"] == TIME)
        # 受理时冻结的 12 秒仍是历史依据，不会因为新版本而被改写。
        assert time_item["duration_seconds"] == 12
        assert time_item["gate_status"] == "待复测"
        blocked = finish(client)
        assert not blocked["ok"]

        retest(client, TIME, 14)
        assert finish(client)["ok"]


class TestAcceptance:
    def test_acceptance_freezes_same_round_and_writes_back_todo(self, client):
        import_first(client)
        accepted = accept(client)
        assert accepted["ok"]
        items = items_of(accepted["acceptance"])
        assert items[SLOT]["accepted_version"] == 1
        assert items[TIME]["duration_seconds"] == 12
        todo = accepted["todo"]
        assert todo["设备编号"] == "M5"
        assert todo["验收清单"][0]["accepted_version"] == 1
        assert todo["可签收项目"] == [SLOT, TIME]

    def test_acceptance_rejects_unknown_device_or_project(self, client):
        import_first(client)
        blocked = client.post("/api/drill/acceptances", json={
            "drill_id": DRILL, "device_id": "M6",
        }).json()
        assert not blocked["ok"]
        assert "M5" in blocked["message"]
        bad = client.post("/api/drill/acceptances", json={
            "drill_id": DRILL, "device_id": "M5", "items": [{"project": "温度巡检"}],
        }).json()
        assert not bad["ok"]

    def test_unanswered_acceptance_retry_returns_same_receipt(self, client):
        import_first(client)
        first = accept(client, message_id="RECEIPT-9")
        assert first["ok"] and first["acceptance"]["id"] == 1
        # “已受理但回包未返回”：操作员重试同一回执号，只补发回执。
        retry = accept(client, message_id="RECEIPT-9")
        assert retry["ok"] and retry["duplicate"]
        assert retry["acceptance"]["id"] == 1
        assert len(drill.acceptance_detail()) == 1

    def test_second_acceptance_does_not_create_new_record(self, client):
        import_first(client)
        accept(client)
        again = accept(client)
        assert again["ok"] and again["duplicate"]
        assert len(drill.acceptance_detail()) == 1


class TestFinishAndEvidence:
    def test_cannot_finish_with_open_retest(self, client):
        import_first(client)
        accept(client)
        correct(client, TIME, "待复测", correction_id="C-3")
        blocked = finish(client)
        assert not blocked["ok"]
        assert TIME in blocked["message"]

    def test_retest_then_finish_shows_both_histories(self, client):
        import_first(client)
        accept(client)
        correct(client, TIME, "待复测", correction_id="C-4")
        assert retest(client, TIME, 10)["ok"]
        closed = finish(client, checks=[
            {"project": SLOT, "accepted_version": "1"},
            {"project": TIME, "accepted_version": "3"},
        ])
        assert closed["ok"]

        slot = client.get("/api/drill/evidence", params={
            "drill_id": DRILL, "device_id": "M5", "project": SLOT,
        }).json()
        time = client.get("/api/drill/evidence", params={
            "drill_id": DRILL, "device_id": "M5", "project": TIME,
        }).json()
        # 读槽：受理与签收都在第一次报告的 v1，只有一轮历史。
        assert slot["history"] == [slot["history"][0]]
        assert slot["signed"]["version"] == 1
        assert slot["signed"]["conclusion"] == "通过"
        # 用时：受理冻结 12 秒 v1，更正 v2，补测 v3，签收落在 v3 的 10 秒。
        assert [version["version"] for version in time["history"]] == [1, 2, 3]
        assert time["accepted_version"] == 1
        assert time["duration_seconds"] == 12
        assert time["signed"]["version"] == 3
        assert time["signed"]["duration_seconds"] == 10
        assert time["signed"]["source"] == "补测"

    def test_cannot_sign_off_another_device_or_version(self, client):
        import_first(client)
        accept(client)
        correct(client, TIME, "待复测", correction_id="C-5")
        retest(client, TIME, 10)

        # 另一台设备 M6 既没有验收资格，也不能用它的结论记通过。
        wrong_device = client.post("/api/drill/acceptances/finish", json={
            "drill_id": DRILL, "device_id": "M6",
        }).json()
        assert not wrong_device["ok"]
        assert "M5" in wrong_device["message"]
        check_wrong_device = finish(client, checks=[{
            "project": SLOT, "device_id": "M6",
        }])
        assert not check_wrong_device["ok"]

        # 用时不能拿更正前的 v1（12 秒）记过关，也不能拿没有补测的读槽版本。
        wrong_version = finish(client, checks=[{"project": TIME, "accepted_version": "1"}])
        assert not wrong_version["ok"]
        assert "v3" in wrong_version["message"]

        evidence = client.get("/api/drill/evidence", params={
            "drill_id": DRILL, "device_id": "M5", "project": TIME,
            "accepted_version": "1",
        }).json()
        # 核对接口允许查看历史轮次，但明确返回受理版本，不让历史版本冒充签收。
        assert evidence["ok"] and evidence["accepted_version"] == 1

    def test_finish_is_idempotent(self, client):
        import_first(client)
        accept(client)
        closed = finish(client)
        assert closed["ok"]
        again = finish(client)
        assert again["ok"] and again["duplicate"]
        assert len(drill.acceptance_detail()) == 1


class TestConcurrency:
    def test_correction_and_acceptance_together_keep_slot_on_m5(self, client):
        """更正和设备验收并发提交：读槽结论仍与原设备关联，用时进入复测待办。"""
        import_first(client)
        barrier = threading.Barrier(2)
        results: dict[str, dict] = {}

        def send_correction():
            barrier.wait()
            results["correction"] = correct(client_unbound(), TIME, "待复测", correction_id="RACE-1")

        def send_acceptance():
            barrier.wait()
            results["acceptance"] = client_unbound().post("/api/drill/acceptances", json={
                "drill_id": DRILL, "device_id": "M5",
            }).json()

        def client_unbound():
            return TestClient(app)

        threads = [threading.Thread(target=send_correction), threading.Thread(target=send_acceptance)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert results["correction"]["ok"]
        assert results["acceptance"]["ok"]
        # 并发下无论谁先提交，读槽都绑定 M5 且保持通过；用时处于复测待办。
        todo = client.get("/api/drill/todos", params={"drill_id": DRILL}).json()["items"][0]
        assert todo["设备编号"] == "M5"
        items = {item["project"]: item for item in todo["验收清单"]}
        assert items[SLOT]["设备编号"] == "M5"
        assert items[SLOT]["conclusion"] == "通过"
        # 用时被更正后处于复测待办；待办可核对补测情况。
        assert items[TIME]["retest"]
        assert client.get("/api/drill/evidence", params={
            "drill_id": DRILL, "device_id": "M5", "project": SLOT,
        }).json()["ok"]
