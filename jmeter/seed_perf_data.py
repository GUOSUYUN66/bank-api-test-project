# -*- coding: utf-8 -*-
"""压测数据准备：创建 100 个付款账户（各充值 100 万元）+ 1 个收款账户，输出 accounts.csv"""
import csv
import os

import requests

API = "http://127.0.0.1:8000/api/v1"
HERE = os.path.dirname(os.path.abspath(__file__))


def open_and_fund(name, amount=None):
    r = requests.post(API + "/accounts", json={"customer_name": name, "id_no": "440101200001010011"}, timeout=5).json()
    assert r["code"] == 0, r
    no = r["data"]["account_no"]
    if amount:
        r = requests.post(API + "/deposit", json={"account_no": no, "amount": amount}, timeout=5).json()
        assert r["code"] == 0, r
    return no


def main():
    payers = [open_and_fund(f"压测客户{i:03d}", 1000000) for i in range(100)]
    payee = open_and_fund("压测收款户")
    with open(os.path.join(HERE, "accounts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["account_no", "payee"])
        for no in payers:
            w.writerow([no, payee])
    print(f"就绪：100 个付款账户（各 100 万元），收款账户 {payee}")


if __name__ == "__main__":
    main()