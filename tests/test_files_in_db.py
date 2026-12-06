"""The original file of every document version is kept in the database, so a host with no disk keeps it."""
import shutil

import httpx

from .conftest import ADMIN


def test_a_file_is_served_from_the_database_when_its_disk_copy_is_gone(admin, hub, hub_app, tmp_path):
    admin.create_workspace("shop", "mahi80/shop")
    art = admin.add_artifact("Shop BRD", "brd", "shop", text="# Shop\n\nOrders and refunds.\n")
    c = httpx.Client(base_url=hub, headers={"X-Agent-Token": ADMIN})
    first = c.get(f"/api/artifacts/{art['id']}/file")
    assert first.status_code == 200 and first.content == b"# Shop\n\nOrders and refunds.\n"
    store = hub_app.state.store
    v = store.get_version(art["id"])
    assert store.get_blob(v["id"]) == first.content
    shutil.rmtree(tmp_path / "files")                       # a restart on a host with no disk: the folder is new
    again = c.get(f"/api/artifacts/{art['id']}/file")
    assert again.status_code == 200 and again.content == first.content
    assert again.headers["content-disposition"].startswith("attachment; filename*=UTF-8''")


def test_a_file_over_the_limit_stays_on_disk_only(admin, hub_app, monkeypatch):
    monkeypatch.setenv("AGENTCOLLAB_DB_FILE_MB", "0.000001")
    assert hub_app.state.store.put_blob(1, b"more than one byte") is False
