"""内置使用手册 API 测试：目录排序、文档详情翻页、图片输出与路径穿越拦截。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_list_and_read_tutorial_docs(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STRONG_MODEL", "gpt-4o")
    monkeypatch.setenv("FAST_MODEL", "gpt-4o-mini")

    with TestClient(create_app()) as client:
        res = client.get("/api/tutorial/docs")
        assert res.status_code == 200
        docs = res.json()
        assert len(docs) == 8
        assert docs[0]["id"] == "README"
        assert docs[0]["group"] == "总览"
        assert docs[1]["id"] == "01-quickstart-and-setup"
        assert docs[-1]["id"] == "07-system-tools-and-best-practices"

        detail = client.get("/api/tutorial/docs/02-first-playthrough")
        assert detail.status_code == 200
        payload = detail.json()
        assert payload["prev_id"] == "01-quickstart-and-setup"
        assert payload["next_id"] == "03-stage-director-mastery"
        assert "落日残碑" in payload["markdown"]

        with_ext = client.get("/api/tutorial/docs/02-first-playthrough.md")
        assert with_ext.status_code == 200
        assert with_ext.json()["id"] == "02-first-playthrough"


def test_tutorial_images_and_security_guards(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("STRONG_MODEL", "gpt-4o")
    monkeypatch.setenv("FAST_MODEL", "gpt-4o-mini")

    with TestClient(create_app()) as client:
        img = client.get("/api/tutorial/images/01-workbench-onboarding.png")
        assert img.status_code == 200
        assert img.headers["content-type"].startswith("image/png")
        assert len(img.content) > 0

        # 非法文档 ID 与路径穿越（%2F 路由未匹配返回 404，非法字符返回 400）
        res_traversal = client.get("/api/tutorial/docs/..%2F01_PRD")
        assert res_traversal.status_code in (400, 404)
        assert client.get("/api/tutorial/docs/bad$id").status_code == 400
        assert client.get("/api/tutorial/docs/not_exists").status_code == 404

        # 非法图片名、扩展名与路径穿越
        assert client.get("/api/tutorial/images/foo.svg").status_code == 400
        res_img_traversal = client.get("/api/tutorial/images/..%2FREADME.png")
        assert res_img_traversal.status_code in (400, 404)
        assert client.get("/api/tutorial/images/..README.png").status_code == 400
        assert client.get("/api/tutorial/images/missing.png").status_code == 404
