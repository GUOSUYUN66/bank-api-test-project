# -*- coding: utf-8 -*-
"""pytest 夹具：独立测试库 + 内嵌启动被测服务 + 公共工具"""
import os
import sqlite3
import tempfile
import threading
import time

import pytest
import requests

# 必须在导入 app 前指定独立测试数据库，避免污染运行库
_TMP_DB = os.path.join(tempfile.mkdtemp(prefix="bank_test_"), "test_bank.db")
os.environ["BANK_DB_PATH"] = _TMP_DB

import uvicorn  # noqa: E402
from app.main import app  # noqa: E402

BASE_URL = "http://127.0.0.1:8765"
API = BASE_URL + "/api/v1"


@pytest.fixture(scope="session", autouse=True)
def server():
    config = uvicorn.Config(app, host="127.0.0.1", port=8765, log_level="warning")
    srv = uvicorn.Server(config)
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(100):
        try:
            requests.get(BASE_URL + "/docs", timeout=0.5)
            break
        except requests.ConnectionError:
            time.sleep(0.1)
    else:
        raise RuntimeError("被测服务启动失败")
    yield
    srv.should_exit = True
    t.join(timeout=5)


@pytest.fixture(scope="session")
def db_path():
    return _TMP_DB


@pytest.fixture()
def new_account():
    """每个用例独立的开户工厂，保证用例间数据隔离"""
    created = []

    def _open(name="测试客户", id_no="440101200001010011"):
        r = requests.post(API + "/accounts", json={"customer_name": name, "id_no": id_no}, timeout=5)
        body = r.json()
        assert body["code"] == 0, body
        created.append(body["data"]["account_no"])
        return body["data"]

    return _open


@pytest.fixture()
def funded_account(new_account):
    """开户并预存 1000 元的账户"""
    acc = new_account()
    r = requests.post(API + "/deposit", json={"account_no": acc["account_no"], "amount": 1000}, timeout=5)
    assert r.json()["code"] == 0
    acc["balance"] = 1000.0
    return acc


def sql_query(db_path, sql, args=()):
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()