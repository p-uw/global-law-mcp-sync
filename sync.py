import os
import json
import glob
import sqlite3
import subprocess

REPO_DIR = "./global-law"
SQL_FILE = "batch_insert.sql"
MAX_ROWS_PER_RUN = 40000
BATCH_SIZE = 2000

def escape_sql(val):
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"

def extract_records():
    # 1. リポジトリ内の全ファイル構造をログに出力（確認用）
    all_files = []
    for root, dirs, files in os.walk(REPO_DIR):
        if ".git" in root:
            continue
        for f in files:
            all_files.append(os.path.join(root, f))
    print(f"Total files found in global-law: {len(all_files)}")
    for sample in all_files[:30]:
        print("  Sample file:", sample)

    # 2. SQLiteデータベースファイル(.db / .sqlite)が含まれている場合
    for fp in all_files:
        if fp.endswith((".db", ".sqlite", ".sqlite3")):
            print("Reading SQLite index:", fp)
            conn = sqlite3.connect(fp)
            cur = conn.cursor()
            cur.execute("SELECT name FROM sqlite_master WHERE type='table';")
            tables = [r[0] for r in cur.fetchall()]
            print("  Tables:", tables)
            for t in tables:
                cur.execute(f"PRAGMA table_info({t});")
                cols = [c[1] for c in cur.fetchall()]
                print(f"  Columns in {t}:", cols)
                if any(k in cols for k in ["title", "name", "law_title"]) and any(k in cols for k in ["path", "file_path", "file"]):
                    cur.execute(f"SELECT * FROM {t}")
                    for row in cur.fetchall():
                        rec = dict(zip(cols, row))
                        country = str(rec.get("country") or rec.get("jurisdiction") or rec.get("country_code") or "unknown").lower()
                        title = rec.get("title") or rec.get("name") or rec.get("law_title")
                        path = rec.get("path") or rec.get("file_path") or rec.get("file")
                        if title and path:
                            yield {
                                "country_code": country,
                                "law_number": rec.get("number") or rec.get("citation") or rec.get("law_number"),
                                "title": title,
                                "category": rec.get("type") or rec.get("category"),
                                "repo_name": f"{country}-law",
                                "file_path": path,
                                "effective_date": rec.get("date") or rec.get("effective_date")
                            }
            conn.close()

    # 3. JSON / JSONL ファイルが含まれている場合（辞書型のみ安全に処理）
    for fp in all_files:
        if fp.endswith((".json", ".jsonl")):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                    if not content:
                        continue
                    items = []
                    if content.startswith("["):
                        parsed = json.loads(content)
                        if isinstance(parsed, list):
                            items = parsed
                    else:
                        for line in content.splitlines():
                            line = line.strip()
                            if line.startswith("{"):
                                items.append(json.loads(line))
                    for item in items:
                        if not isinstance(item, dict):
                            continue
                        country = str(item.get("country") or item.get("jurisdiction") or "unknown").lower()
                        title = item.get("title") or item.get("name")
                        path = item.get("path") or item.get("file_path")
                        if title and path:
                            yield {
                                "country_code": country,
                                "law_number": item.get("number") or item.get("citation"),
                                "title": title,
                                "category": item.get("type") or item.get("category"),
                                "repo_name": f"{country}-law",
                                "file_path": path,
                                "effective_date": item.get("date") or item.get("effective_date")
                            }
            except Exception as e:
                print(f"Skip {fp}: {e}")

def main():
    count = 0
    batch = []

    with open(SQL_FILE, "w", encoding="utf-8") as out:
        for rec in extract_records():
            row = (
                f"({escape_sql(rec['country_code'])}, "
                f"{escape_sql(rec['law_number'])}, "
                f"{escape_sql(rec['title'])}, "
                f"{escape_sql(rec['category'])}, "
                f"{escape_sql(rec['repo_name'])}, "
                f"{escape_sql(rec['file_path'])}, "
                f"{escape_sql(rec['effective_date'])})"
            )
            batch.append(row)
            count += 1

            if len(batch) >= BATCH_SIZE:
                out.write(
                    "INSERT OR IGNORE INTO laws "
                    "(country_code, law_number, title, category, repo_name, file_path, effective_date) VALUES\n"
                    + ",\n".join(batch) + ";\n"
                )
                batch = []

            if count >= MAX_ROWS_PER_RUN:
                break

        if batch:
            out.write(
                "INSERT OR IGNORE INTO laws "
                "(country_code, law_number, title, category, repo_name, file_path, effective_date) VALUES\n"
                + ",\n".join(batch) + ";\n"
            )

    print(f"Generated {count} rows.")
    if count > 0:
        subprocess.run(
            ["npx", "wrangler", "d1", "execute", "global-law-index", "--remote", f"--file={SQL_FILE}"],
            check=True
        )
    else:
        print("No matching index records found. Check sample files printed above.")

if __name__ == "__main__":
    main()
