"""Optional integration check using exported real generations and a private temporary store."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from app.config import Settings
from app.store import Store


@pytest.mark.skipif(not os.getenv("FACTORY_VERIFIED_DIR"), reason="Provide two real generation bundles")
def test_shared_order_privacy_and_rollback(tmp_path):
    root = Path(os.environ["FACTORY_VERIFIED_DIR"])
    store = Store(Settings(data_dir=tmp_path, max_revisions=2))
    ids = []
    for manifest in sorted(root.glob("*.json")):
        if not manifest.with_suffix(".stl").is_file():
            continue
        record = json.loads(manifest.read_bytes())
        if record["kind"] != "generate":
            continue
        assert record["llm_calls"] >= 2 and record["dfm"]["watertight"] and record["dfm"]["step_valid"]
        files = {kind: manifest.with_suffix("." + kind).read_bytes() for kind in ("stl", "step")}
        assert all(
            hashlib.sha256(data).hexdigest() == record["sha256"][kind] for kind, data in files.items()
        )
        store.save("author", record, **files)
        ids.append(record["id"])
        if len(ids) == 2:
            break
    assert len(ids) == 2, "Provide two distinct exports with matching .json, .stl and .step files"
    assert store.history("visitor") == []
    for order in (ids, ids[::-1]):
        store.publish(*order)
        shared = store.history("visitor")
        assert [item["id"] for item in shared] == order
        assert all(item["published"] == 1 for item in shared)
        assert store.get("visitor", order[1])["id"] == order[1]
        for bad in ("none", order[0], "missing"):
            with pytest.raises(ValueError):
                store.publish(order[0], bad)
            assert store.history("visitor") == shared
        with pytest.raises(FileNotFoundError):
            store.remove("author", order[1])
    store.publish(ids[1])
    assert [x["id"] for x in store.history("author")] == ids
    assert [x["id"] for x in store.history("visitor")] == [ids[1]]
    store.publish("none")
    assert not store.history("visitor")
    for uid in ids:
        with pytest.raises(FileNotFoundError):
            store.get("visitor", uid)
        assert store.get("author", uid)["id"] == uid
