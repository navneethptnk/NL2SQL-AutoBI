"""Tests for dynamic auto-introspection, CSV upload, and auto-scrap lifecycle management."""

from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.dataset_manager import DatasetLifecycleManager
from backend.main import create_app, get_dataset_manager


def test_upload_swap_scraps_previous_sqlite_file_and_introspects_schema(tmp_path: Path) -> None:
    storage_dir = tmp_path / "storage"
    settings = Settings(DATABASE_URL="sqlite:///./olist.db", STORAGE_DIR=str(storage_dir))
    manager = DatasetLifecycleManager(settings=settings)

    # 1. Upload Company A dataset
    csv_a = b"order_id,customer_name,amount,order_date\n1,Alice,150.5,2026-01-10\n2,Bob,220.0,2026-02-14\n"
    res_a = manager.upload_csvs([("company_a_orders.csv", csv_a)], dataset_name="Company A")
    assert res_a["is_custom_dataset"] is True
    assert res_a["scrapped_previous"] is False
    assert res_a["table_counts"] == {"company_a_orders": 2}
    db_files_after_a = list(storage_dir.glob("upload_*.db"))
    assert len(db_files_after_a) == 1
    first_db_file = db_files_after_a[0]

    # Verify auto-introspected retriever & suggested questions
    assert "company_a_orders" in manager.retriever.tables_by_name
    assert len(manager.retriever.suggest_example_questions()) >= 3

    # 2. Swap to Company B multi-CSV dataset -> Company A file MUST be deleted
    csv_b_emp = b"emp_id,dept_id,name,salary\n10,1,Carol,90000\n11,2,Dave,110000\n"
    csv_b_dept = b"dept_id,dept_name\n1,Engineering\n2,Sales\n"
    res_b = manager.upload_csvs(
        [("employees.csv", csv_b_emp), ("departments.csv", csv_b_dept)],
        dataset_name="Company B HR",
    )
    assert res_b["scrapped_previous"] is True
    assert res_b["table_counts"] == {"employees": 2, "departments": 2}
    assert not first_db_file.exists(), "Old uploaded dataset file was NOT deleted on swap!"
    db_files_after_b = list(storage_dir.glob("upload_*.db"))
    assert len(db_files_after_b) == 1

    # Verify inferred join edge across uploaded CSVs sharing dept_id
    ctx = manager.retriever.retrieve("Total salary by dept_name")
    assert "employees" in ctx.table_names
    assert "departments" in ctx.table_names
    assert any("dept_id" in j for j in manager.retriever.registry["join_graph"])

    # Verify read-only SQL works on new dataset
    cols, rows, cnt, _, _ = manager.db.execute_read_only(
        "SELECT d.dept_name, SUM(e.salary) AS total_sal "
        "FROM employees e JOIN departments d ON e.dept_id = d.dept_id "
        "GROUP BY d.dept_name ORDER BY total_sal DESC"
    )
    assert cnt == 2
    assert rows[0]["dept_name"] == "Sales"

    # 3. Scrap active dataset explicitly -> 0 upload files remain
    res_scrap = manager.scrap_active_dataset()
    assert res_scrap["scrapped_previous"] is True
    assert res_scrap["is_custom_dataset"] is False
    assert list(storage_dir.glob("upload_*.db*")) == []
    assert not (storage_dir / "active_state.json").exists()
    manager.db.dispose()


def test_invalid_upload_does_not_scrap_active_dataset(tmp_path: Path) -> None:
    storage_dir = tmp_path / "storage"
    settings = Settings(DATABASE_URL="sqlite:///./olist.db", STORAGE_DIR=str(storage_dir))
    manager = DatasetLifecycleManager(settings=settings)

    manager.upload_csvs([("valid.csv", b"id,val\n1,10\n")], dataset_name="Valid")
    assert len(list(storage_dir.glob("upload_*.db"))) == 1

    # Attempt invalid non-CSV upload -> should fail BEFORE scrapping Valid
    try:
        manager.upload_csvs([("malware.exe", b"MZ...")])
        assert False, "Expected ValueError"
    except ValueError:
        pass

    assert manager.is_custom_dataset is True
    assert manager.dataset_name == "Valid"
    assert len(list(storage_dir.glob("upload_*.db"))) == 1
    manager.db.dispose()


def test_supabase_postgres_mode_drops_workspace_schema_cascade(tmp_path: Path) -> None:
    """Verify Supabase/Postgres scrap executes DROP SCHEMA ... CASCADE."""
    storage_dir = tmp_path / "storage"
    pg_settings = Settings(
        DATABASE_URL="postgresql+psycopg://user:pass@localhost:5432/postgres",
        STORAGE_DIR=str(storage_dir),
        UPLOAD_WORKSPACE_SCHEMA="nl2sql_workspace",
    )

    executed_sql: list[str] = []
    mock_conn = MagicMock()
    mock_conn.execute.side_effect = lambda stmt, *a, **kw: executed_sql.append(str(stmt))
    mock_engine = MagicMock()
    mock_engine.begin.return_value.__enter__.return_value = mock_conn

    mock_inspector = MagicMock()
    mock_inspector.get_table_names.return_value = ["old_table"]

    with (
        patch("backend.dataset_manager.create_engine", return_value=mock_engine),
        patch("backend.dataset_manager.inspect", return_value=mock_inspector),
        patch("backend.dataset_manager.DatabaseManager") as mock_db_cls,
        patch("backend.dataset_manager.SchemaRetriever.from_engine"),
    ):
        mock_db_cls.return_value.dialect = "postgresql"
        mock_db_cls.return_value.pg_schema = None
        mock_db_cls.return_value.get_table_counts.return_value = {}

        mgr = DatasetLifecycleManager(settings=pg_settings)
        res = mgr.scrap_active_dataset(clear_default_postgres=True)
        assert res["scrapped_previous"] is True
        assert any('DROP SCHEMA IF EXISTS "nl2sql_workspace" CASCADE' in s for s in executed_sql)
        assert any('DROP TABLE IF EXISTS "public"."old_table" CASCADE' in s for s in executed_sql)


def test_postgres_url_auto_normalizes_to_psycopg_and_folder_filenames_strip_paths(tmp_path: Path) -> None:
    s1 = Settings(DATABASE_URL="postgresql://user:pw@host:5432/db")
    assert s1.resolved_database_url == "postgresql+psycopg://user:pw@host:5432/db"
    s2 = Settings(DATABASE_URL="postgres://user:pw@host:5432/db")
    assert s2.resolved_database_url == "postgresql+psycopg://user:pw@host:5432/db"

    storage_dir = tmp_path / "folder_storage"
    mgr = DatasetLifecycleManager(settings=Settings(DATABASE_URL="sqlite:///./olist.db", STORAGE_DIR=str(storage_dir)))
    res = mgr.upload_csvs([("acme_folder/orders.csv", b"id,amt\n1,50\n")], dataset_name="acme_folder")
    assert res["table_counts"] == {"orders": 1}
    mgr.scrap_active_dataset()
    mgr.db.dispose()


def test_fastapi_upload_status_and_scrap_endpoints(tmp_path: Path) -> None:
    storage_dir = tmp_path / "api_storage"
    settings = Settings(DATABASE_URL="sqlite:///./olist.db", STORAGE_DIR=str(storage_dir))
    test_manager = DatasetLifecycleManager(settings=settings)

    app = create_app()
    app.dependency_overrides = {}

    with patch("backend.main.get_dataset_manager", return_value=test_manager):
        client = TestClient(app)

        # Upload CSV via multipart/form-data
        up = client.post(
            "/api/datasets/upload",
            data={"dataset_name": "SaaS Metrics"},
            files=[("files", ("saas_mrr.csv", b"month,mrr\n2026-01,12000\n2026-02,15500\n", "text/csv"))],
        )
        assert up.status_code == 200
        body = up.json()
        assert body["dataset_name"] == "SaaS Metrics"
        assert body["is_custom_dataset"] is True
        assert body["table_counts"] == {"saas_mrr": 2}

        # Examples endpoint dynamically adapts to uploaded table
        ex = client.get("/api/examples")
        assert ex.status_code == 200
        assert any("saas_mrr" in item["question"] for item in ex.json())

        # Scrap endpoint deletes uploaded dataset and restores default Olist
        scrap = client.delete("/api/datasets/active")
        assert scrap.status_code == 200
        assert scrap.json()["scrapped_previous"] is True
        assert scrap.json()["is_custom_dataset"] is False
        assert "orders" in scrap.json()["table_counts"]

    test_manager.db.dispose()
    get_dataset_manager.cache_clear()
