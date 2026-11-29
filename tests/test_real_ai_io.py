import base64
import json
from io import BytesIO
from urllib.parse import quote

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend import llm_client
from backend.main import create_app
from backend.models import ECNForm
from backend.seed import CARTON, CERTIFICATE


def test_template_download_upload_and_desensitized_export():
    with TestClient(create_app(":memory:")) as client:
        templates = client.get("/api/templates").json()
        assert len(templates) == 5
        malformed = client.post("/api/ecns/import-file", json={
            "filename": "broken.pdf", "text": "This is plain text", "use_ai": False,
        })
        assert malformed.status_code == 422
        for template in templates:
            download = client.get(template["download_url"])
            assert download.status_code == 200
            assert "attachment" in download.headers["content-disposition"]
            result = client.post(f"/api/templates/{template['id']}/parse", json={"use_ai": False})
            assert result.status_code == 200
            fields = result.json()["parsed_fields"]
            form = ECNForm.model_validate(fields)
            if template["id"] == "blank-xlsx":
                assert result.json()["field_count"] == 0
            if template["id"] == "erp-repeat-xlsx":
                assert form.parent_ecn_id == CERTIFICATE
                assert form.inventory_query.finished_goods_sales.quantity_states["stock_qty"] == "CONFIRMED_ZERO"
                uploaded = client.post("/api/ecns/import-file", json={
                    "filename": template["filename"],
                    "content_base64": base64.b64encode(download.content).decode(),
                    "use_ai": False,
                })
                assert uploaded.status_code == 200
                assert uploaded.json()["parsed_fields"]["product_version"] == "V2.1"
            if template["id"] == "real-pdf-cert":
                assert form.product_code == "KT0469"
                assert fields["source_evidence"]["extraction_method"] == "repository_transcription"
                assert form.inventory_query.semi_finished_pmc.quantity_states["stock_qty"] == "PENDING_CHECK"
        headers = {"X-Actor": quote("洪佳萍"), "X-Department": quote("业务部")}
        validation = f"/api/ecns/{CARTON}/assessments/validation"
        assert client.post(validation, headers=headers).status_code == 200
        assert client.post(f"{validation}/review", headers=headers, json={"decision": "ACCEPT"}).status_code == 200
        exported = client.get(f"/api/ecns/{CARTON}/export-xlsx?desensitize=true")
        assert exported.status_code == 200
        workbook = load_workbook(BytesIO(exported.content), data_only=True)
        cells = {value for sheet in workbook for row in sheet.values for value in row}
        assert {"待核实", "通知签收", "存量处置"} <= cells
        assert any(isinstance(value, str) and "深圳山***有限公司" in value for value in cells)
        assert not any(isinstance(value, str) and "深圳山泽基业科技有限公司" in value for value in cells)


def test_mocked_deepseek_routing_preserves_review_contract(monkeypatch):
    requests = []

    def respond(request, timeout):
        requests.append(json.loads(request.data))
        return BytesIO(json.dumps({"choices": [{"message": {
            "reasoning_content": "x" * 350,
            "content": '```json\n{"ai_insight":"检查财务签核","risk_insights":["采购涨价"]}\n```',
        }}]}).encode())

    monkeypatch.setenv("PCIC_AI_PROVIDER", "deepseek")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-config-1234")
    monkeypatch.setenv("PCIC_FORCE_LIVE_AI", "1")
    monkeypatch.setattr(llm_client, "urlopen", respond)
    headers = {"X-Actor": quote("洪佳萍"), "X-Department": quote("业务部")}
    url = f"/api/ecns/{CARTON}/assessments/routing"
    with TestClient(create_app(":memory:")) as client:
        status = client.get("/api/ai/status").json()
        assert status["api_key_masked"] == "sk-test***1234"
        generated = client.post(url, headers=headers)
        assert generated.status_code == 200
        recommendation = generated.json()
        assert recommendation["departments"]["财务部"]["required"]
        assert recommendation["ai_engine"]["ai_insight"] == "检查财务签核"
        assert len(recommendation["ai_engine"]["reasoning_summary"]) == 300
        reviewed = client.post(f"{url}/review", headers=headers, json={"decision": "ACCEPT"})
        assert reviewed.status_code == 200
    assert len(requests) == 1
    assert requests[0]["model"] == "deepseek-flash"
    assert requests[0]["max_tokens"] >= 1500
    assert requests[0]["response_format"] == {"type": "json_object"}


def test_live_import_prefers_source_fields_and_nlq_masks_prompt(monkeypatch):
    monkeypatch.setattr(llm_client, "get_ai_config", lambda: {"live": True})
    meta = {"provider": "deepseek", "model": "deepseek-flash", "live": True}
    monkeypatch.setattr(llm_client, "extract_ecn_from_text", lambda *_: ({"parsed_fields": {
        "product_code": "GUESSED", "after_change": "增加覆膜",
        "inventory_query": {"finished_goods_sales": {"stock_qty": 999}},
    }}, meta))

    def analysis(_, context):
        assert "深圳山泽基业科技有限公司" not in json.dumps(context, ensure_ascii=False)
        return {"summary": "深圳山泽基业科技有限公司的库存分析"}, meta

    monkeypatch.setattr(llm_client, "request_json", analysis)
    with TestClient(create_app(":memory:")) as client:
        parsed = client.post("/api/ecns/import-file", json={
            "filename": "draft.csv", "text": "产品品号,成品库存量\nKT0469,0",
        }).json()
        fields = parsed["parsed_fields"]
        assert fields["product_code"] == "KT0469"
        assert fields["after_change"] == "增加覆膜"
        assert fields["inventory_query"]["finished_goods_sales"]["stock_qty"] == 0
        response = client.post("/api/nlq?desensitize=true", json={
            "query": "深圳山泽基业科技有限公司的库存和审批汇总", "as_of": "2026-11-28",
        })
        assert response.status_code == 200
        assert response.json()["intent"] == "AI_INSIGHT"
        assert "深圳山***有限公司" in response.json()["summary"]


def test_default_ai_configuration_and_pytest_guard(monkeypatch):
    monkeypatch.setattr(llm_client, "_settings", {})
    for name in ("PCIC_AI_PROVIDER", "PCIC_DEEPSEEK_MODEL", "DEEPSEEK_API_KEY", "PCIC_FORCE_LIVE_AI"):
        monkeypatch.delenv(name, raising=False)
    assert llm_client.get_ai_config()["live"] is False

    monkeypatch.setenv("PCIC_AI_PROVIDER", "deepseek")
    assert llm_client.get_ai_config()["provider"] == "deepseek"
    assert llm_client.request_json("Do not call a live provider", {}) == ({}, llm_client.deterministic_meta())
    monkeypatch.delenv("PCIC_AI_PROVIDER")
    monkeypatch.setenv("PCIC_FORCE_LIVE_AI", "1")
    assert llm_client.get_ai_config()["live"] is True

    monkeypatch.delenv("PCIC_FORCE_LIVE_AI")
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    config = llm_client.get_ai_config()
    assert (config["provider"], config["model"], config["live"]) == ("deepseek", "deepseek-flash", True)
    assert config["api_key_masked"] == "sk-94e0***ef69"

    monkeypatch.setenv("DEEPSEEK_API_KEY", "")
    assert llm_client.get_ai_config()["live"] is False
    assert llm_client.get_ai_config()["api_key_masked"] is None


def test_ai_config_switches_and_tests_connectivity_with_mocked_providers(monkeypatch):
    monkeypatch.setattr(llm_client, "_settings", {})
    monkeypatch.setenv("PCIC_FORCE_LIVE_AI", "1")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test-config-1234")
    monkeypatch.setenv("PCIC_CODEX_MODEL", "codex-test")
    monkeypatch.setattr(llm_client, "_codex_path", lambda: "codex-test.cmd")

    def respond(request, timeout):
        assert json.loads(request.data)["model"] == "deepseek-flash"
        return BytesIO(b'{"choices":[{"message":{"content":"{\\"ok\\":true}"}}]}')

    def codex(cli, model, instructions, context):
        assert (cli, model) == ("codex-test.cmd", "codex-test")
        raise OSError("CLI unavailable")

    monkeypatch.setattr(llm_client, "urlopen", respond)
    monkeypatch.setattr(llm_client, "_codex", codex)
    with TestClient(create_app(":memory:")) as client:
        deepseek = client.post("/api/ai/config", json={"provider": "deepseek", "model": "deepseek-flash", "test": True})
        assert deepseek.status_code == 200
        assert deepseek.json()["connectivity"]["ok"] is True
        assert deepseek.json()["api_key_masked"] == "sk-test***1234"
        assert "sk-test-config-1234" not in deepseek.text

        codex_status = client.post("/api/ai/config", json={"provider": "codex", "model": None, "test": True}).json()
        assert codex_status["model"] == "codex-test"
        assert codex_status["connectivity"] == {
            "ok": False, "ai_meta": llm_client.deterministic_meta(fallback_from="codex"),
        }
        rules = client.post("/api/ai/config", json={"provider": "deterministic", "test": True}).json()
        assert rules["provider"] == "deterministic"
        assert rules["connectivity"]["ai_meta"] == llm_client.deterministic_meta()
        assert client.get("/api/ai/status").json()["provider"] == "deterministic"


@pytest.mark.parametrize("file_type", ["docx", "csv", "tsv", "txt", "json"])
def test_text_and_word_uploads_accept_browser_base64(file_type):
    notice = "产品品号：PHASE2-ITEM\n变更后状况：增加防潮覆膜"
    if file_type == "docx":
        document = Document()
        document.add_paragraph(notice)
        output = BytesIO()
        document.save(output)
        content = output.getvalue()
    elif file_type == "json":
        content = json.dumps({"product_code": "PHASE2-ITEM", "after_change": "增加防潮覆膜"}).encode()
    elif file_type in {"csv", "tsv"}:
        sep = "," if file_type == "csv" else "\t"
        content = f"产品品号{sep}变更后状况\nPHASE2-ITEM{sep}增加防潮覆膜".encode("utf-8-sig")
    else:
        content = notice.encode()

    filename = f"客户变更.{file_type}"
    with TestClient(create_app(":memory:")) as client:
        response = client.post("/api/ecns/import-file", json={
            "filename": filename, "content_base64": base64.b64encode(content).decode(), "use_ai": True,
        })
        assert response.status_code == 200
        result = response.json()
        assert result["file_type"] == file_type
        assert result["parsed_fields"]["product_code"] == "PHASE2-ITEM"
        assert result["parsed_fields"]["after_change"] == "增加防潮覆膜"
        assert result["source_evidence"]["import_source_file"] == filename
        assert result["ai_meta"]["live"] is False


def test_pdf_import_round_trips_inventory_and_source_evidence_in_new_draft():
    headers = {"X-Actor": quote("洪佳萍"), "X-Department": quote("业务部")}
    with TestClient(create_app(":memory:")) as client:
        pdf = client.get("/api/templates/real-pdf-cert/download")
        template = next(row for row in client.get("/api/templates").json() if row["id"] == "real-pdf-cert")
        imported = client.post("/api/ecns/import-file", json={
            "filename": template["filename"], "content_base64": base64.b64encode(pdf.content).decode(), "use_ai": True,
        })
        assert imported.status_code == 200
        result = imported.json()
        created = client.post("/api/ecns", headers=headers, json=result["parsed_fields"])
        assert created.status_code == 201
        draft = client.get(f"/api/ecns/{created.json()['ecn_id']}").json()
        assert draft["source_pdf"] == template["filename"]
        assert draft["source_evidence"] == result["source_evidence"]
        inventory = draft["inventory_query"]
        assert inventory["finished_goods_sales"]["stock_qty"] == 0
        assert inventory["finished_goods_sales"]["quantity_states"]["stock_qty"] == "CONFIRMED_ZERO"
        assert inventory["semi_finished_pmc"]["stock_qty"] is None
        assert inventory["semi_finished_pmc"]["quantity_states"]["stock_qty"] == "PENDING_CHECK"


def test_free_text_extraction_returns_ai_provenance_and_inventory(monkeypatch):
    meta = {"provider": "deepseek", "model": "deepseek-flash", "live": True}
    notice = "山泽客户在微信要求下一批纸箱增加防潮覆膜，仓库确认旧纸箱库存为零。"
    filename = "AI_自由文本提取.txt"

    def extract(text, source):
        assert (text, source) == (notice, filename)
        return {"parsed_fields": {
            "after_change": "增加防潮覆膜",
            "inventory_query": {"material_warehouse": {"stock_qty": 0}},
        }}, meta

    monkeypatch.setattr(llm_client, "get_ai_config", lambda: {"live": True})
    monkeypatch.setattr(llm_client, "extract_ecn_from_text", extract)
    with TestClient(create_app(":memory:")) as client:
        response = client.post("/api/ai/extract-form", json={"filename": filename, "text": notice})
        assert response.status_code == 200
        result = response.json()
        assert result["parsed_fields"]["after_change"] == "增加防潮覆膜"
        assert result["parsed_fields"]["inventory_query"]["material_warehouse"]["stock_qty"] == 0
        assert result["source_evidence"]["raw_text_preview"] == notice
        assert result["ai_meta"] == meta
