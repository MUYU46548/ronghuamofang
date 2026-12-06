# -*- coding: utf-8 -*-
"""洗一个**已经生成的** .docx 的中文标点（形态 + 中文字体）。

规则实现只有一份：`utils/text_norm`（形态）+ `utils/docx_punct`（文档层、字体）。
本文件只是 CLI 外壳，样式与其它 `scripts/*.py` 一致（argparse + 中文提示 + 退出码）。

## 什么时候用它

- 作者在 Word 里手改过的成品（改完不会回流到 md，`stage7` 也管不了它）
- 外部来稿 / 旧版本生成、还没走归一化的老 docx
- 想确认一份 docx 到底脏不脏：`--check`（不写盘，脏就退出码 1，可挂门禁）

## 用法

  .venv/Scripts/python.exe scripts/docx_punct.py 书稿.docx
      → 同目录生成 `书稿（标点修订）.docx`（原文件不动）

  .venv/Scripts/python.exe scripts/docx_punct.py 书稿.docx -o 新.docx
  .venv/Scripts/python.exe scripts/docx_punct.py 书稿.docx --check
  .venv/Scripts/python.exe scripts/docx_punct.py 书稿.docx --no-font
  .venv/Scripts/python.exe scripts/docx_punct.py 书稿.docx --font 霞鹜文楷

覆盖原文件请自己挪：本脚本**不提供原地覆盖**（docx 是不可再生成品，
一次误覆盖就是一次事故），要覆盖就 `-o` 指回原路径，由你亲手决定。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from utils.docx_punct import main as _main            # noqa: E402

if __name__ == "__main__":
    sys.exit(_main())
