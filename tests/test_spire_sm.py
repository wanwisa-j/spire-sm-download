import sys
from argparse import Namespace
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import spire_soil_moisture as sm  # noqa: E402

HDF = b"\x89HDF\r\n\x1a\n" + b"x" * 32


def cfg(tmp_path, **kw):
    a = Namespace(lookback_days=kw.pop("lookback", 5), no_resume=kw.pop("no_resume", False),
                  data_dir=str(tmp_path), products=kw.pop("products", ["d-hssm"]))
    c = sm.Config(a)
    c.api_key = "k"
    c.overlap = 2
    return c


class Resp:
    def __init__(self, status=200, data=None, content=b""):
        self.status_code, self._d, self.content = status, data or {}, content

    def json(self):
        return self._d


class FakeSession:
    """list endpoint -> files for that date; file endpoint -> bytes."""

    def __init__(self, files_by_date, blobs=None, fail_download=()):
        self.files, self.blobs, self.fail = files_by_date, blobs or {}, set(fail_download)
        self.calls = []

    def get(self, url, **kw):
        self.calls.append(url)
        if "params" in kw:
            return Resp(200, {"files": self.files.get(kw["params"]["date"], [])})
        name = url.rsplit("/", 1)[1]
        if name in self.fail:
            return Resp(404)
        return Resp(200, content=self.blobs.get(name, HDF))


def fname(d, prod="d-hssm"):
    return f"smi.{d}.t12z.100m.{prod}.thailand.v0201.nc"


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(sm.time, "sleep", lambda s: None)


def test_rel_path_layout():
    assert sm.rel_path(fname("20261121")) == f"spire/d-hssm/nc/2026/11/{fname('20261121')}"
    assert sm.rel_path(fname("20261121", "d-hssm-nrt")).startswith("spire/d-hssm-nrt/nc/2026/11/")
    with pytest.raises(ValueError):
        sm.rel_path("smi.20261121.t12z.100m.d-hssm.thailand.v0201.zip")


def test_downloads_into_layout_and_is_idempotent(tmp_path):
    c = cfg(tmp_path)
    s = FakeSession({"2026-11-20": [fname("20261120")]})
    st = sm.run(c, s, today=date(2026, 11, 22))
    assert st["downloaded"] == 1 and not st["errors"]
    assert (tmp_path / "spire/d-hssm/nc/2026/11" / fname("20261120")).read_bytes() == HDF
    assert not list(tmp_path.rglob("*.part"))
    st2 = sm.run(c, FakeSession({"2026-11-20": [fname("20261120")]}), today=date(2026, 11, 22))
    assert st2["downloaded"] == 0 and st2["skipped"] == 1 and sm.exit_code(st2) == sm.EXIT_OK


def test_resume_starts_from_newest_file_minus_overlap(tmp_path):
    d = tmp_path / "spire/d-hssm/nc/2026/11"
    d.mkdir(parents=True)
    (d / fname("20261115")).write_bytes(HDF)
    assert sm.latest_local_date(tmp_path, "d-hssm") == date(2026, 11, 15)
    assert sm.start_date(cfg(tmp_path), "d-hssm", date(2026, 11, 22)) == date(2026, 11, 13)
    assert sm.start_date(cfg(tmp_path, no_resume=True), "d-hssm", date(2026, 11, 22)) == date(2026, 11, 17)


def test_resume_caps_at_api_window(tmp_path):
    d = tmp_path / "spire/d-hssm/nc/2026/01"
    d.mkdir(parents=True)
    (d / fname("20260101")).write_bytes(HDF)
    assert sm.start_date(cfg(tmp_path), "d-hssm", date(2026, 11, 22)) == date(2026, 11, 22) - sm.timedelta(days=170)


def test_empty_listing_is_success(tmp_path):
    st = sm.run(cfg(tmp_path), FakeSession({}), today=date(2026, 11, 22))
    assert st["downloaded"] == 0 and sm.exit_code(st) == sm.EXIT_OK


def test_failed_download_is_partial_not_silent(tmp_path):
    c = cfg(tmp_path)
    s = FakeSession({"2026-11-20": [fname("20261120")], "2026-11-21": [fname("20261121")]},
                    fail_download=[fname("20261121")])
    st = sm.run(c, s, today=date(2026, 11, 22))
    assert st["downloaded"] == 1 and len(st["errors"]) == 1
    assert sm.exit_code(st) == sm.EXIT_PARTIAL
    assert not (tmp_path / "spire/d-hssm/nc/2026/11" / fname("20261121")).exists()


def test_everything_failing_is_hard_failure(tmp_path):
    s = FakeSession({"2026-11-21": [fname("20261121")]}, fail_download=[fname("20261121")])
    assert sm.exit_code(sm.run(cfg(tmp_path), s, today=date(2026, 11, 22))) == sm.EXIT_FAIL


def test_bad_signature_is_discarded(tmp_path):
    s = FakeSession({"2026-11-21": [fname("20261121")]}, blobs={fname("20261121"): b"<html>error</html>"})
    st = sm.run(cfg(tmp_path), s, today=date(2026, 11, 22))
    assert st["downloaded"] == 0 and st["errors"] and not list(tmp_path.rglob("*.nc"))


def test_config_errors(tmp_path, monkeypatch):
    monkeypatch.delenv("SPIRE_API_KEY", raising=False)
    monkeypatch.setattr(sm, "load_dotenv", lambda *_: None)
    assert sm.main(["--data-dir", str(tmp_path), "--env-file", "/nonexistent"]) == sm.EXIT_CONFIG
    monkeypatch.setenv("SPIRE_API_KEY", "k")
    assert sm.main(["--data-dir", str(tmp_path), "--products", "nope"]) == sm.EXIT_CONFIG


def test_lock_blocks_second_run(tmp_path, monkeypatch):
    import fcntl
    monkeypatch.setenv("SPIRE_API_KEY", "k")
    monkeypatch.setattr(sm, "load_dotenv", lambda *_: None)
    held = open(tmp_path / ".spire_sm.lock", "w")
    fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    assert sm.main(["--data-dir", str(tmp_path)]) == sm.EXIT_PARTIAL
