import os
import json
import sqlite3
import subprocess
import urllib.request

REPO_DIR = "./global-law"
SQL_FILE = "batch_insert.sql"
MAX_ROWS_PER_RUN = 40000
BATCH_SIZE = 2000

def escape_sql(val):
    if val is None:
        return "NULL"
    return "'" + str(val).replace("'", "''") + "'"

def extract_records():
    # 1. manifest.json と各ディレクトリの jurisdiction.json をすべて正しくパースする
    for root, dirs, files in os.walk(REPO_DIR):
        if ".git" in root:
            continue
        for fname in files:
            if fname not in ("jurisdiction.json", "manifest.json"):
                continue
            fp = os.path.join(root, fname)
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    data = json.load(f)
            except Exception:
                continue

            # パスから国・法域名を推定 (例: ./global-law/japan/national -> japan)
            rel_parts = os.path.relpath(root, REPO_DIR).split(os.sep)
            country_slug = rel_parts[0] if rel_parts[0] != "." else "global"

            # manifest.json の場合（複数エントリを含む）
            entries = []
            if isinstance(data, list):
                entries = data
            elif isinstance(data, dict):
                if "repositories" in data and isinstance(data["repositories"], list):
                    entries = data["repositories"]
                elif "jurisdictions" in data and isinstance(data["jurisdictions"], list):
                    entries = data["jurisdictions"]
                else:
                    entries = [data]

            for item in entries:
                if not isinstance(item, dict):
                    continue
                country_code = str(
                    item.get("country_code")
                    or item.get("code")
                    or item.get("iso2")
                    or country_slug
                ).lower()
                title = (
                    item.get("name")
                    or item.get("title")
                    or item.get("label")
                    or "/".join(rel_parts)
                )
                repo = (
                    item.get("repo")
                    or item.get("repository")
                    or item.get("github_repo")
                    or f"lexifina/{country_slug}-law"
                )
                # repo名からオーナー部分を正規化
                repo_name = repo.split("/")[-1] if "/" in str(repo) else str(repo)
                file_path = item.get("path") or "/".join(rel_parts)

                yield {
                    "country_code": country_code,
                    "law_number": item.get("id") or item.get("jurisdiction_id"),
                    "title": title,
                    "category": item.get("level") or item.get("type") or "jurisdiction",
                    "repo_name": repo_name,
                    "file_path": file_path,
                    "effective_date": item.get("updated_at") or item.get("last_updated")
                }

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

if __name__ == "__main__":
    main()
