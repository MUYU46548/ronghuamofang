# -*- coding: utf-8 -*-
"""NovelForge SQLite 运行记录层。

管理四张表（架构文档 v2 5.2）：
  runs        —— 运行实例
  chapter_log —— 章节执行日志（含自评分）
  cost_log    —— Token/费用明细
  summary_log —— 摘要链版本
"""
import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  started_at TEXT, finished_at TEXT,
  plan_json TEXT, status TEXT
);
CREATE TABLE IF NOT EXISTS chapter_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER, stage INTEGER, chapter INTEGER,
  status TEXT, attempts INTEGER, quality INTEGER,
  tokens_in INTEGER, tokens_out INTEGER,
  cost_yuan REAL, error TEXT, session_id TEXT,
  UNIQUE(run_id, stage, chapter)
);
CREATE TABLE IF NOT EXISTS cost_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER, stage INTEGER, chapter INTEGER,
  model TEXT, tokens_in INTEGER, tokens_out INTEGER,
  cache_read INTEGER DEFAULT 0,
  cost_yuan REAL, called_at TEXT,
  estimated INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS summary_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id INTEGER, rollup_index INTEGER, path TEXT, created_at TEXT
);
"""


#: 账本路径（CWD 相对，与 orchestrator / nf_api 同源）。
#: 有常量是为了让**旁路读者**（如 utils/input_guard 的预警）不必各自硬编码一份，
#: 也不会因为某处改了路径而读到另一个库。
DB_REL = "logs/runs.db"


class _ReadOnlyLedger:
    """只读账本薄壳：只暴露 `input_token_stats`（2026-11-29）。

    为什么单独造一个而不是直接用 `RunDB`：`RunDB.__init__` 会 mkdir + 建表，
    而预警是纯读的旁路设施，不该在客户端构造路径上留下写副作用。
    """

    def __init__(self, conn):
        self.conn = conn

    def input_token_stats(self, stage=None, sample=200):
        sql = "SELECT tokens_in FROM cost_log WHERE COALESCE(tokens_in,0) > 0"
        args = []
        if stage is not None:
            sql += " AND stage=?"
            args.append(stage)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(sample))
        try:
            vals = sorted(int(r[0]) for r in self.conn.execute(sql, args).fetchall())
        except Exception:                            # noqa: BLE001
            return {"median": None, "p90": None, "max": None, "n": 0}
        n = len(vals)
        if n == 0:
            return {"median": None, "p90": None, "max": None, "n": 0}
        median = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) // 2
        p90 = vals[min(n - 1, int(n * 0.9))]
        return {"median": int(median), "p90": int(p90), "max": int(vals[-1]), "n": n}


def now_iso():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


class RunDB:
    """SQLite 封装：惰性建表；连接跨线程可用（stage6 分卷并发记账），写操作串行化。"""

    def __init__(self, db_path):
        import threading
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        # check_same_thread=False：允许 worker 线程写（charge_cost）；写经 _lock 串行
        self.conn = sqlite3.connect(str(self.path), check_same_thread=False)
        with self._lock:
            self.conn.executescript(SCHEMA)
            self._migrate()
            self.conn.commit()

    def _write(self, sql, args=()):
        """线程安全的写入口（execute+commit 串行化）。"""
        with self._lock:
            self.conn.execute(sql, args)
            self.conn.commit()

    # ---------- runs ----------
    def start_run(self, plan_json=""):
        self._write(
            "INSERT INTO runs (started_at, plan_json, status) VALUES (?, ?, 'running')",
            (now_iso(), plan_json))
        return self.conn.execute("SELECT last_insert_rowid()").fetchone()[0]

    def finish_run(self, run_id, status):
        self._write(
            "UPDATE runs SET finished_at=?, status=? WHERE id=?",
            (now_iso(), status, run_id))

    def finish_run_if_running(self, run_id, status="crashed"):
        """幂等补偿：仅当该 run 仍是 'running' 时才收尾。

        用于编排层 finally 兜底——正常路径已 finish 过的不受影响（幂等），
        异常/崩溃路径留下的 status='running' 脏行由这里清零。
        返回是否实际更新（True = 确有脏行被收敛）。
        """
        if run_id is None:
            return False
        with self._lock:
            cur = self.conn.execute(
                "UPDATE runs SET finished_at=?, status=? WHERE id=? AND status='running'",
                (now_iso(), status, run_id))
            self.conn.commit()
        return cur.rowcount > 0

    def sweep_stale_running(self):
        """启动清扫：把历史遗留的 status='running' 脏行统一收敛为 'interrupted'。

        finally 兜底只收敛**本进程这一条** run；进程被强杀（taskkill / 崩溃 /
        断电）时它自己也死了，脏行会永远留在库里 —— 第14次试跑就攒下两条
        （runs 13/15），`nfctl status` 的"进行中"与成本统计都会被它们污染。
        orchestrator **每次启动**调用一次：此刻本进程还没开跑，库里所有
        'running' 必是历史遗留。返回收敛行数。
        """
        with self._lock:
            cur = self.conn.execute(
                "UPDATE runs SET finished_at=?, status='interrupted' "
                "WHERE status='running'", (now_iso(),))
            self.conn.commit()
        return cur.rowcount

    # ---------- chapter_log ----------
    def log_chapter(self, run_id, stage, chapter, status, attempts=1, quality=None,
                    tokens_in=0, tokens_out=0, cost_yuan=0.0, error=None, session_id=None):
        self._write(
            """INSERT INTO chapter_log
               (run_id, stage, chapter, status, attempts, quality,
                tokens_in, tokens_out, cost_yuan, error, session_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(run_id, stage, chapter) DO UPDATE SET
                 status=excluded.status, attempts=excluded.attempts,
                 quality=excluded.quality, error=excluded.error""",
            (run_id, stage, chapter, status, attempts, quality,
             tokens_in, tokens_out, cost_yuan, error, session_id))

    def chapter_status(self, run_id, stage, chapter):
        row = self.conn.execute(
            "SELECT status FROM chapter_log WHERE run_id=? AND stage=? AND chapter=?",
            (run_id, stage, chapter)).fetchone()
        return row[0] if row else None

    # ---------- cost_log ----------
    def log_cost(self, run_id, stage, chapter, model, tokens_in, tokens_out, cost_yuan,
                 estimated=0, cache_read=0):
        self._write(
            "INSERT INTO cost_log (run_id, stage, chapter, model, tokens_in, tokens_out,"
            " cache_read, cost_yuan, called_at, estimated) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (run_id, stage, chapter, model, tokens_in, tokens_out, cache_read, cost_yuan,
             now_iso(), 1 if estimated else 0))

    def _migrate(self):
        """幂等迁移：为旧库 cost_log 补 estimated / cache_read 列。"""
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(cost_log)")]
        if "estimated" not in cols:
            self.conn.execute("ALTER TABLE cost_log ADD COLUMN estimated INTEGER DEFAULT 0")
        if "cache_read" not in cols:
            self.conn.execute("ALTER TABLE cost_log ADD COLUMN cache_read INTEGER DEFAULT 0")

    def sum_cost(self, run_id=None, stage=None):
        sql = "SELECT COALESCE(SUM(cost_yuan),0) FROM cost_log WHERE 1=1"
        args = []
        if run_id is not None:
            sql += " AND run_id=?"
            args.append(run_id)
        if stage is not None:
            sql += " AND stage=?"
            args.append(stage)
        return self.conn.execute(sql, args).fetchone()[0]

    def sum_tokens(self, run_id=None, stage=None, chapter=None):
        """累计 token（输入 + 输出）。token 级熔断的**唯一记账来源**。

        2026-10-03：engine: hermes 下 `cost_yuan` 恒 0（订阅流量）→ 金额熔断是虚设，
        唯一的止烧口径就是这里。round 语义：按 run_id 归集 = “一轮”
        （每次 orchestrator.run() 新建 run_id，--from N 重跑即新的一轮）。
        2026-11-27（P0-5）：加 `chapter`，供“单章预算”按章归集；
        `chapter=None` 时与旧行为逐字一致。
        """
        sql = ("SELECT COALESCE(SUM(COALESCE(tokens_in,0) + COALESCE(tokens_out,0)),0)"
               " FROM cost_log WHERE 1=1")
        args = []
        if run_id is not None:
            sql += " AND run_id=?"
            args.append(run_id)
        if stage is not None:
            sql += " AND stage=?"
            args.append(stage)
        if chapter is not None:
            sql += " AND chapter=?"
            args.append(chapter)
        return int(self.conn.execute(sql, args).fetchone()[0] or 0)

    def max_call_tokens_out(self, run_id=None):
        """单次调用里**最大的输出** token 数（用于单请求上限的比对/熔断）。"""
        sql = "SELECT COALESCE(MAX(tokens_out),0) FROM cost_log WHERE 1=1"
        args = []
        if run_id is not None:
            sql += " AND run_id=?"
            args.append(run_id)
        return int(self.conn.execute(sql, args).fetchone()[0] or 0)

    def input_token_stats(self, stage=None, sample=200):
        """该阶段**历史单次输入 token** 的中位数 / P90 / 样本数（2026-11-29）。

        用途：输入量异常预警的基准（不写死阈值）。真机数据显示同一个阶段的
        “中位”与“P90”能差 20 倍（stage4: 中位 6.8 万 / 最大 338 万），
        所以阈值必须相对各自阶段的历史分布，而不是一个全局常数。

        `sample`：只看最近 N 次，避免几个月前的老量级把基准拖偏。
        返回 {"median", "p90", "max", "n"}；样本不足时 median=None（调用方跳过预警）。
        """
        sql = "SELECT tokens_in FROM cost_log WHERE COALESCE(tokens_in,0) > 0"
        args = []
        if stage is not None:
            sql += " AND stage=?"
            args.append(stage)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(int(sample))
        try:
            vals = sorted(int(r[0]) for r in self.conn.execute(sql, args).fetchall())
        except Exception:                                    # noqa: BLE001
            return {"median": None, "p90": None, "max": None, "n": 0}
        n = len(vals)
        if n == 0:
            return {"median": None, "p90": None, "max": None, "n": 0}
        median = vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) // 2
        p90 = vals[min(n - 1, int(n * 0.9))]
        return {"median": int(median), "p90": int(p90), "max": int(vals[-1]), "n": n}

    # ---------- summary_log ----------
    def log_summary(self, run_id, rollup_index, path):
        self._write(
            "INSERT INTO summary_log (run_id, rollup_index, path, created_at) VALUES (?,?,?,?)",
            (run_id, rollup_index, path, now_iso()))

    def close(self):
        self.conn.close()
