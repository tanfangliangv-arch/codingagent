# Contributing to CodingAgent

感谢你对 **CodingAgent** 的关注！欢迎所有形式的代码贡献、问题反馈、文档完善与新工具扩展。

## 开发环境搭建

```bash
git clone https://github.com/tanfangliangv-arch/codingagent.git
cd codingagent
python3 -m venv .venv
source .venv/bin/activate
pip install --no-build-isolation -e ".[dev]"
```

## 运行测试与验证

提交 PR 前请确保所有测试与离线 Demo 均通过：

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 examples/custom_tool_example.py
PYTHONPATH=src python3 -m codingagent demo
```

## 编码规范

1. 保持核心模块（`src/codingagent/`）**零强制第三方依赖**，兼容 Python 3.9+（文件顶部使用 `from __future__ import annotations`）。
2. 为所有新功能、工具和安全规则补充对应的单元测试。
3. 遵循 [Conventional Commits](https://www.conventionalcommits.org/) 提交规范（`feat:`, `fix:`, `refactor:`, `docs:`, `test:`, `chore:`）。
4. 新增工具务必正确声明 `ToolRiskLevel`（`READ` / `WRITE` / `EXECUTE`），涉及文件读写须经过 `PathGuard` 校验，涉及文件修改须写入 `FileSnapshotJournal`。
