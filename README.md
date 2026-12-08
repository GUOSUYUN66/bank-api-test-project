# 银行核心接口自动化与性能测试项目

个人实战项目：自建模拟银行核心业务 API（开户/存取款/转账/流水），完成 **pytest 接口自动化（48 例全通过）+ JMeter 性能压测（70 并发 11,230 请求 0 错误）+ SQL 资金对账** 的全流程质量保障。

## 快速开始

```bash
pip install -r requirements.txt

# 接口自动化（内嵌启动被测服务）
python -m pytest tests --html=reports/pytest-report.html --self-contained-html

# 性能压测（需 JMeter 5.6+ 与 Java 8+）
python -m uvicorn app.main:app --port 8000     # 终端 A
python jmeter/seed_perf_data.py                # 终端 B
jmeter -n -t jmeter/bank_perf.jmx -l reports/perf-results.jtl -e -o reports/jmeter-dashboard
```

## 关键结果

| 项 | 结果 |
|---|---|
| 自动化用例 | 48/48 通过（功能/边界/异常/并发原子性/资金守恒/SQL 落库校验） |
| 缺陷 | 发现并修复 1 个严重级单笔限额校验缺陷（BANK-001） |
| 性能 | 185.2 TPS，0 错误；查询 P95 805ms，转账 P95 1,109ms |
| 压测后对账 | 资金守恒、借贷一致、无透支 |

详细方案与分析见 [docs/技术文档.md](docs/技术文档.md)；
报告：`reports/pytest-report.html`、`reports/jmeter-dashboard/index.html`。