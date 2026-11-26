"""测试共用夹具。

所有测试的全局数据根 ``VECTOR_DATA_HOME`` 都指向本次用例自己的 ``tmp_path``，
避免读写真机的 ``~/.vector``。会话目录因此落在 ``tmp_path/sessions/{md5}/``。
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _isolate_vector_home(tmp_path, monkeypatch):
    monkeypatch.setenv("VECTOR_DATA_HOME", str(tmp_path))
    yield
